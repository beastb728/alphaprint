"""Shared helpers for the filings collectors: polite fetching with raw snapshots, resumable
progress, timestamp and number parsing.

Every download goes through `fetch_raw`, which keeps the bytes with `save_raw`, logs the fetch in
`fetch_log` and returns the raw path, so parsers can be re-run from disk without the network.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as dtime
from pathlib import Path
from typing import Any

from curl_cffi import requests as cffi_requests

from alphaprint.core import config
from alphaprint.core.http import Fetcher, FetchError, FetchResult
from alphaprint.core.raw import save_raw
from alphaprint.core.store import Store
from alphaprint.core.timeutil import at_ist, now_ist

log = logging.getLogger("alphaprint.filings")

BSE_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.bseindia.com",
}
BSE_REFERER = "https://www.bseindia.com/"
JSON_ACCEPT = {"Accept": "application/json, text/plain, */*"}


# -- store access shared across threads ------------------------------------------------------

class LockedStore:
    """Serialises writes when several collector threads share one Store connection."""

    def __init__(self, store: Store):
        self.store = store
        self.lock = threading.RLock()

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self.store, name)
        if not callable(attr):
            return attr

        def locked(*args: Any, **kwargs: Any) -> Any:
            with self.lock:
                return attr(*args, **kwargs)

        return locked

    def execute(self, sql: str, params: Any = None) -> list[tuple]:
        with self.lock:
            cur = self.store.con.execute(sql, params) if params is not None else \
                self.store.con.execute(sql)
            return cur.fetchall() if cur.description else []


# Errors a parser may raise on malformed source data; collectors log them and move on.
PARSE_ERRORS = (ValueError, KeyError, TypeError, IndexError, AttributeError)


def locked(store: Store | LockedStore) -> LockedStore:
    return store if isinstance(store, LockedStore) else LockedStore(store)


PROGRESS_DDL = """
CREATE TABLE IF NOT EXISTS fil_progress (
    source VARCHAR NOT NULL,
    key VARCHAR NOT NULL,
    status VARCHAR NOT NULL,          -- done | partial | error
    rows INTEGER,
    raw_paths JSON,
    fetched_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL,
    error VARCHAR,
    PRIMARY KEY (source, key)
);
"""


def ensure_tables(store: LockedStore) -> None:
    store.execute(PROGRESS_DDL)


def progress_status(store: LockedStore, source: str, key: str) -> str | None:
    rows = store.execute("SELECT status FROM fil_progress WHERE source = ? AND key = ?",
                         [source, key])
    return rows[0][0] if rows else None


def done_keys(store: LockedStore, source: str) -> set[str]:
    return {r[0] for r in store.execute(
        "SELECT key FROM fil_progress WHERE source = ? AND status = 'done'", [source])}


def set_progress(store: LockedStore, source: str, key: str, status: str, rows: int | None,
                 raw_paths: list[str] | None = None, fetched_at: datetime | None = None,
                 error: str | None = None) -> None:
    store.execute(
        "INSERT OR REPLACE INTO fil_progress VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [source, key, status, rows, json.dumps(raw_paths or []), fetched_at, now_ist(),
         error[:500] if error else None],
    )


def window_status(end: date, settle_days: int = 3) -> str:
    """Windows that end within the last few days may still receive filings: mark them partial
    so the next run fetches them again."""
    return "partial" if end >= date.today() - timedelta(days=settle_days) else "done"


# -- fetching with raw snapshots ------------------------------------------------------------

@dataclass(slots=True)
class Raw:
    content: bytes
    path: Path
    fetched_at: datetime
    url: str


# Seconds to wait before the one retry on a fresh session after a network failure.
NET_RETRY_WAIT = 30.0


def renew_session(fetcher: Fetcher) -> None:
    """Give the fetcher a fresh HTTP session (new connections, new DNS lookups).

    After a laptop sleep the old session's pooled connections are dead and every request on them
    times out, while a new session answers at once. This replaces core's private `_session`;
    fakes without one are left alone.
    """
    old = getattr(fetcher, "_session", None)
    if old is None:
        return
    fetcher._session = cffi_requests.Session(impersonate="chrome")
    fetcher._nse_warm = False  # re-warm NSE cookies on the new session
    with contextlib.suppress(Exception):
        old.close()


def request(fetcher: Fetcher, url: str, *, params: dict | None = None,
            headers: dict | None = None, referer: str | None = None,
            post_data: dict | None = None) -> FetchResult:
    """One request through the core Fetcher (its pacing and retries). A network failure (no HTTP
    status, e.g. every try timed out) gets one more try on a fresh session after a pause."""
    for attempt in (1, 2):
        try:
            if post_data is not None:
                return fetcher.post(url, post_data, headers=headers, referer=referer)
            return fetcher.get(url, params=params, headers=headers, referer=referer)
        except FetchError as exc:
            if exc.status is not None or attempt == 2:
                raise
            log.warning("network failure on %s; new HTTP session, retrying in %.0f s",
                        url, NET_RETRY_WAIT)
            renew_session(fetcher)
            time.sleep(NET_RETRY_WAIT)
    raise AssertionError("unreachable")


def fetch_raw(store: LockedStore, fetcher: Fetcher, source: str, key: str, url: str,
              ext: str, *, params: dict | None = None, headers: dict | None = None,
              referer: str | None = None, post_data: dict | None = None,
              raw_root: Path | None = None) -> Raw:
    """Download once, keep the bytes, log the fetch. Raises FetchError after logging it."""
    try:
        res = request(fetcher, url, params=params, headers=headers, referer=referer,
                      post_data=post_data)
    except FetchError as exc:
        store.log_fetch(source, key, "error", error=str(exc)[:500])
        log.warning("fetch failed %s %s: %s", source, key, exc)
        raise
    fetched_at = now_ist()
    path, digest = save_raw(source, key, res.content, ext, fetched_at=fetched_at, root=raw_root)
    store.log_fetch(source, key, "ok", rows=None, raw_path=path, sha256=digest,
                    fetched_at=fetched_at)
    log.info("fetched %s %s (%d bytes)", source, key, len(res.content))
    return Raw(res.content, path, fetched_at, res.url)


def file_fetched_at(path: Path) -> datetime:
    """When a raw file was fetched, for re-parsing from disk (file modification time, IST)."""
    return datetime.fromtimestamp(path.stat().st_mtime, tz=config.IST)


def raw_files(source: str, pattern: str = "*", root: Path | None = None) -> Iterator[Path]:
    base = (root or config.RAW_DIR) / source
    if not base.exists():
        return iter(())
    return iter(sorted(base.glob(f"*/*/*/{pattern}")))


def find_raw(source: str, key_glob: str, root: Path | None = None) -> Path | None:
    for p in raw_files(source, key_glob, root):
        return p
    return None


# -- parsing helpers ------------------------------------------------------------------------

_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}

_DT_PATTERNS = [
    # 03-Jan-2020 22:38[:27]  /  16-NOV-2026
    re.compile(r"^(\d{1,2})-([A-Za-z]{3})-(\d{4})(?:[ ,]+(\d{1,2})[:-](\d{2})(?:[:-](\d{2}))?)?$"),
]


def parse_nse_dt(text: str | None) -> datetime | None:
    """'03-Jan-2020 22:38', '24-Dec-2026 23:34:27', '03-Dec-2026, 17-37' -> aware IST."""
    if not text:
        return None
    s = text.strip()
    m = _DT_PATTERNS[0].match(s)
    if not m:
        return None
    d, mon, y, hh, mm, ss = m.groups()
    month = _MONTHS.get(mon.lower())
    if not month:
        return None
    return datetime(int(y), month, int(d), int(hh or 0), int(mm or 0), int(ss or 0),
                    tzinfo=config.IST)


def parse_nse_date(text: str | None) -> date | None:
    dt = parse_nse_dt(text)
    return dt.date() if dt else None


def parse_iso_ist(text: str | None) -> datetime | None:
    """BSE '2020-01-02T23:52:32.047' (IST wall clock, no zone) -> aware IST."""
    if not text:
        return None
    s = text.strip().replace(" ", "T")
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.IST)
    return dt


def parse_iso_date(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return date.fromisoformat(text.strip()[:10])
    except ValueError:
        return None


_NUM_JUNK = re.compile(r"[,\s₹]|Rs\.?|INR", re.IGNORECASE)


def num(value: Any) -> float | None:
    """'1,23,456' -> 123456.0; '-', 'NA', 'Nil', None -> None."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    s = _NUM_JUNK.sub("", str(value))
    if s in ("", "-", "--", "NA", "N.A.", "na", "nil", "Nil", "NIL", "null", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def end_of_day(d: date) -> datetime:
    """Conservative publication time for sources that give only a date."""
    return at_ist(d, dtime(23, 59, 59))


def pit_from_date(d: date, fetched_at: datetime) -> tuple[datetime, bool]:
    """Point-in-time stamp for date-only sources (rule 2 and 3 of the architecture):
    if we saw it live before the day ended, the fetch time is exact; otherwise use the end of
    the stated day and flag it as an estimate."""
    eod = end_of_day(d)
    if fetched_at <= eod:
        return fetched_at, False
    return eod, True


def clean(text: Any) -> str | None:
    if text is None:
        return None
    s = re.sub(r"\s+", " ", str(text)).strip()
    return s or None


def date_windows(start: date, end: date, days: int) -> Iterator[tuple[date, date]]:
    d = start
    while d <= end:
        e = min(d + timedelta(days=days - 1), end)
        yield d, e
        d = e + timedelta(days=1)


def month_windows(start: date, end: date) -> Iterator[tuple[date, date]]:
    d = date(start.year, start.month, 1)
    while d <= end:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        yield max(d, start), min(nxt - timedelta(days=1), end)
        d = nxt
