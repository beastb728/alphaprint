"""Polite HTTP client for collectors.

Rules every collector follows (see docs/ARCHITECTURE.md):
- Never bypass CAPTCHAs, logins or paywalls. If a page asks for one, stop and skip that source.
- Pace requests: at least `min_interval` seconds between hits to the same host (NSE: 3s). The
  pace is shared by every collector process on this machine through a lock file per host, so
  two backfills running side by side still stay inside the limit in total.
- Prefer archive and bulk files over JSON APIs; cache with save_raw.
NSE uses bot protection that fingerprints TLS, so requests go through curl_cffi impersonating
a desktop browser and warm the session with the site's home page first. This only presents a
normal browser handshake; it does not defeat any challenge page.
"""

from __future__ import annotations

import fcntl
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from curl_cffi import requests as cffi_requests

from alphaprint.core import config

DEFAULT_INTERVALS = {
    "nseindia.com": 3.0,
    "nsearchives.nseindia.com": 3.0,
    "archives.nseindia.com": 3.0,
    "nseindia.in": 3.0,
    "nsearchives.nseindia.in": 3.0,
    "bseindia.com": 2.0,
    "api.bseindia.com": 2.0,
    "sebi.gov.in": 2.0,
    "crisilratings.com": 2.0,
}

NSE_HOME = "https://www.nseindia.com/"
# NSE now also serves from nseindia.in; both need a warmed session (cookies from the home page).
NSE_DOMAINS = ("nseindia.com", "nseindia.in")


class FetchError(RuntimeError):
    def __init__(self, url: str, status: int | None, message: str = ""):
        super().__init__(f"{status} fetching {url} {message}".strip())
        self.url = url
        self.status = status


@dataclass(slots=True)
class FetchResult:
    url: str
    status: int
    content: bytes
    headers: dict[str, str]

    @property
    def text(self) -> str:
        return self.content.decode("utf-8", errors="replace")


def _host_key(url: str, intervals: dict[str, float] | None = None) -> str:
    """The pacing key for a URL: the longest configured host suffix it matches, else its host."""
    host = urlparse(url).hostname or ""
    table = intervals if intervals is not None else DEFAULT_INTERVALS
    for key in sorted(table, key=len, reverse=True):
        if host == key or host.endswith("." + key):
            return key
    return host


def _nse_domain(url: str) -> str | None:
    host = urlparse(url).hostname or ""
    for dom in NSE_DOMAINS:
        if host == dom or host.endswith("." + dom):
            return dom
    return None


def shared_pace(key: str, wait: float, lock_dir: Path | None = None) -> None:
    """Block until `wait` seconds have passed since any process on this machine last hit `key`,
    then record this hit. One lock file per host under config.LOCK_DIR."""
    lock_dir = Path(lock_dir or config.LOCK_DIR)
    lock_dir.mkdir(parents=True, exist_ok=True)
    safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in key) or "_"
    with open(lock_dir / f"pace-{safe}", "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            fh.seek(0)
            try:
                last = float(fh.read().strip() or 0)
            except ValueError:
                last = 0.0
            delay = wait - (time.time() - last)
            if delay > 0:
                time.sleep(min(delay, wait))
            fh.seek(0)
            fh.truncate()
            fh.write(f"{time.time():.3f}")
            fh.flush()
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


class Fetcher:
    """One shared session per process; reuse it across a collector run.

    shared_pacing=False keeps pacing inside this process only (tests, one-off scripts)."""

    def __init__(self, default_interval: float = 1.0, timeout: float = 30.0, retries: int = 3,
                 intervals: dict[str, float] | None = None, shared_pacing: bool = True,
                 lock_dir: Path | None = None):
        self.default_interval = default_interval
        self.timeout = timeout
        self.retries = retries
        self.intervals = {**DEFAULT_INTERVALS, **(intervals or {})}
        self.shared_pacing = shared_pacing
        self.lock_dir = lock_dir
        self._last_hit: dict[str, float] = {}
        self._session = cffi_requests.Session(impersonate="chrome")
        self._warmed: set[str] = set()

    # Kept for collectors that force a re-warm by setting `fetcher._nse_warm = False`.
    @property
    def _nse_warm(self) -> bool:
        return bool(self._warmed)

    @_nse_warm.setter
    def _nse_warm(self, value: bool) -> None:
        if not value:
            self._warmed.clear()

    def _pace(self, url: str) -> None:
        key = _host_key(url, self.intervals)
        wait = self.intervals.get(key, self.default_interval)
        last = self._last_hit.get(key)
        if last is not None:
            delay = wait - (time.monotonic() - last)
            if delay > 0:
                time.sleep(delay)
        if self.shared_pacing and wait > 0:
            shared_pace(key, wait, self.lock_dir)
        self._last_hit[key] = time.monotonic()

    def _warm(self, domain: str) -> None:
        home = f"https://www.{domain}/"
        self._pace(home)
        self._session.get(home, timeout=self.timeout)
        self._warmed.add(domain)

    def _warm_nse(self) -> None:
        self._warm("nseindia.com")

    def get(self, url: str, *, params: dict | None = None, headers: dict | None = None,
            referer: str | None = None) -> FetchResult:
        return self._request("GET", url, params=params, headers=headers, referer=referer)

    def post(self, url: str, data: dict[str, Any] | str | bytes | None = None, *,
             headers: dict | None = None, referer: str | None = None) -> FetchResult:
        """A paced, retried POST (e.g. SEBI's listing pages paginate by form POST)."""
        return self._request("POST", url, data=data, headers=headers, referer=referer)

    def _request(self, method: str, url: str, *, params: dict | None = None,
                 data: dict[str, Any] | str | bytes | None = None, headers: dict | None = None,
                 referer: str | None = None) -> FetchResult:
        nse = _nse_domain(url)
        hdrs = dict(headers or {})
        if referer:
            hdrs["Referer"] = referer
        elif nse:
            hdrs.setdefault("Referer", f"https://www.{nse}/")
        last_status: int | None = None
        for attempt in range(self.retries):
            try:
                # The warm-up sits inside the retry loop: a timeout on the home page is a
                # network error like any other, never an uncaught curl exception.
                if nse and nse not in self._warmed:
                    self._warm(nse)
                self._pace(url)
                resp = self._session.request(method, url, params=params, data=data,
                                             headers=hdrs, timeout=self.timeout)
            except Exception as exc:  # network errors (curl timeouts, resets, DNS)
                last_status = None
                if nse:
                    self._warmed.discard(nse)
                if attempt == self.retries - 1:
                    raise FetchError(url, None, f"network: {exc}"[:300]) from exc
                time.sleep(2 ** attempt * 2)
                continue
            last_status = resp.status_code
            if resp.status_code == 200:
                return FetchResult(url=str(resp.url), status=200, content=resp.content,
                                   headers={k.lower(): v for k, v in resp.headers.items()})
            if resp.status_code == 404:
                raise FetchError(url, 404)
            if nse and resp.status_code in (401, 403):
                self._warmed.discard(nse)
            time.sleep(2 ** attempt * 3)
        raise FetchError(url, last_status, "after retries")
