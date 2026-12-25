"""Shared helpers for the market-data collectors: store access with lock retries, the raw
cache index, fetch-and-keep, and small parsing utilities.

Every download goes through `fetch_raw`: it reuses a raw file already on disk, otherwise
fetches with the polite `Fetcher`, keeps the bytes with `save_raw` and logs the fetch.
"""

from __future__ import annotations

import fcntl
import io
import json
import re
import time
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

import duckdb
from curl_cffi.curl import CurlError
from curl_cffi.requests.exceptions import RequestException

from alphaprint.core import config
from alphaprint.core.http import DEFAULT_INTERVALS, Fetcher, FetchError, _host_key
from alphaprint.core.raw import safe_key, save_raw
from alphaprint.core.store import Store
from alphaprint.core.timeutil import now_ist

NSE_ARCHIVES = "https://nsearchives.nseindia.com"
NSE_WWW = "https://www.nseindia.com"

# fetch_log statuses written by this workstream
OK = "ok"
MISSING = "missing"  # the source answered 404: holiday, or a file that never existed
ERROR = "error"

MONTHS = ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"]


# -- store ------------------------------------------------------------------------------------
@contextmanager
def open_store(path: str | Path | None = None, wait_s: float = 600.0) -> Iterator[Store]:
    """Open the store, waiting while another process holds DuckDB's write lock. Collectors
    keep connections short so a backfill and ad-hoc reads can share one file."""
    deadline = time.monotonic() + wait_s
    while True:
        try:
            store = Store(path)
            break
        except duckdb.IOException as exc:
            if "lock" not in str(exc).lower() or time.monotonic() > deadline:
                raise
            time.sleep(2.0)
    try:
        yield store
    finally:
        store.close()


def one(con, sql: str, params: list | None = None) -> tuple | None:
    """First row of a query, fully drained. duckdb 2.0.1 leaves `.fetchone()` results open,
    and the next `register()` on that connection then fails with ResourceInUseException."""
    rows = con.execute(sql, params or []).fetchall()
    return rows[0] if rows else None


def done_keys(store: Store, source: str, statuses: tuple[str, ...] = (OK, MISSING)) -> set[str]:
    rows = store.con.execute(
        "SELECT DISTINCT fetch_key FROM fetch_log WHERE source = ? "
        "AND list_contains(?::VARCHAR[], status)", [source, list(statuses)]).fetchall()
    return {r[0] for r in rows}


# -- raw cache --------------------------------------------------------------------------------
class RawCache:
    """Index of raw snapshots already on disk for one source, keyed by the safe key."""

    def __init__(self, source: str, root: Path | None = None):
        self.source = source
        self.root = (root or config.RAW_DIR) / safe_key(source)
        self._index: dict[str, Path] | None = None

    def _build(self) -> dict[str, Path]:
        index: dict[str, Path] = {}
        if self.root.exists():
            for p in sorted(self.root.glob("*/*/*/*")):
                index[p.name.rsplit(".", 1)[0]] = p  # later fetch dates win
        return index

    def get(self, key: str) -> Path | None:
        if self._index is None:
            self._index = self._build()
        return self._index.get(safe_key(key))

    def add(self, key: str, path: Path) -> None:
        if self._index is None:
            self._index = self._build()
        self._index[safe_key(key)] = path

    def all(self) -> dict[str, Path]:
        if self._index is None:
            self._index = self._build()
        return dict(self._index)


def shared_pace(url: str, interval: float | None = None, lock_dir: Path | None = None) -> None:
    """Pace requests per host across all of this workstream's processes, so two backfills
    running side by side still hit a host at most once per its interval (NSE: 3 s). The
    in-process Fetcher pacing still applies on top."""
    key = _host_key(url)
    wait = interval if interval is not None else DEFAULT_INTERVALS.get(key, 1.0)
    lock_dir = lock_dir or (config.DATA_DIR / "dev" / "locks")
    lock_dir.mkdir(parents=True, exist_ok=True)
    path = lock_dir / f"pace-{safe_key(key)}"
    with open(path, "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        try:
            fh.seek(0)
            last = float(fh.read().strip() or 0)
            delay = wait - (time.time() - last)
            if delay > 0:
                time.sleep(delay)
            fh.seek(0)
            fh.truncate()
            fh.write(f"{time.time():.3f}")
            fh.flush()
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _get_with_network_retry(fetcher: Fetcher, url: str):
    """Fetcher.get, but a raw curl error (the NSE warm-up request sits outside Fetcher's retry
    loop) is retried once after 30 s and then reported as a FetchError instead of crashing a
    multi-hour backfill."""
    for attempt in range(2):
        try:
            return fetcher.get(url)
        except (CurlError, RequestException) as exc:
            fetcher._nse_warm = False  # force a fresh warm-up on the next try
            if attempt == 1:
                raise FetchError(url, None, f"network: {exc}"[:300]) from exc
            time.sleep(30)
    raise AssertionError("unreachable")


@dataclass(slots=True)
class Fetched:
    key: str
    content: bytes | None  # None when the source has no such file (404)
    path: Path | None
    fetched_at: datetime
    from_cache: bool
    status: str
    url: str
    headers: dict[str, str] | None = None


def fetch_raw(fetcher: Fetcher | None, source: str, key: str, url: str, ext: str,
              cache: RawCache | None = None, log: list[dict] | None = None,
              refresh: bool = False, root: Path | None = None,
              keep_headers: bool = False) -> Fetched:
    """Return the bytes for `key`, from the raw cache when present, else from the network.

    Fetch results are appended to `log` (dicts for Store.log_fetch) so callers can write
    them in the same short store transaction as the parsed rows."""
    cache = cache or RawCache(source, root)
    if not refresh:
        hit = cache.get(key)
        if hit is not None:
            mtime = datetime.fromtimestamp(hit.stat().st_mtime, tz=config.IST)
            headers = None
            hpath = cache.get(f"{key}.headers")
            if hpath is not None:
                headers = json.loads(hpath.read_text())
            return Fetched(key, hit.read_bytes(), hit, mtime, True, OK, url, headers)
    if fetcher is None:
        raise RuntimeError(f"{source}/{key} is not cached and no fetcher was given")
    shared_pace(url)
    fetched_at = now_ist()
    try:
        res = _get_with_network_retry(fetcher, url)
    except FetchError as exc:
        status = MISSING if exc.status == 404 else ERROR
        if log is not None:
            log.append({"source": source, "fetch_key": key, "status": status,
                        "error": str(exc)[:500], "fetched_at": fetched_at})
        return Fetched(key, None, None, fetched_at, False, status, url)
    path, digest = save_raw(source, key, res.content, ext, fetched_at=fetched_at, root=root)
    cache.add(key, path)
    if keep_headers:
        hp, _ = save_raw(source, f"{key}.headers", json.dumps(res.headers).encode(), "json",
                         fetched_at=fetched_at, root=root)
        cache.add(f"{key}.headers", hp)
    if log is not None:
        log.append({"source": source, "fetch_key": key, "status": OK, "raw_path": path,
                    "sha256": digest, "fetched_at": fetched_at})
    return Fetched(key, res.content, path, fetched_at, False, OK, url, res.headers)


def write_log(store: Store, log: list[dict], rows: int | None = None) -> None:
    for entry in log:
        store.log_fetch(rows=entry.pop("rows", rows), **entry)
    log.clear()


# -- parsing utilities ------------------------------------------------------------------------
PARSE_ERRORS = (ValueError, KeyError, IndexError, TypeError, zipfile.BadZipFile,
                UnicodeDecodeError, StopIteration, AttributeError)


def unzip_first(content: bytes, suffix: str = ".csv") -> bytes:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = [n for n in zf.namelist() if n.lower().endswith(suffix)]
        if not names:
            raise ValueError(f"no {suffix} member in zip: {zf.namelist()}")
        return zf.read(names[0])


def unzip_all(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        return {n: zf.read(n) for n in zf.namelist() if not n.endswith("/")}


_NUM_JUNK = re.compile(r"[,\s₹]")


def num(value: object) -> float | None:
    """Parse '1,23,456.70', ' 12 ', '-', '' or None into a float (None when blank)."""
    if value is None:
        return None
    if isinstance(value, int | float):
        return float(value)
    s = _NUM_JUNK.sub("", str(value)).replace("Rs.", "").replace("Rs", "")
    if s in ("", "-", "--", "NA", "N.A.", "nan", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_date(value: object) -> date | None:
    """Parse the date spellings NSE uses: 02-JAN-2020, 02-Jan-2020, 2020-01-02, 02/01/2020,
    24-Dec-26."""
    if value is None:
        return None
    s = str(value).strip()
    if s in ("", "-", "NA"):
        return None
    for fmt in ("%d-%b-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%y", "%d %b %Y",
                "%d-%B-%Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y"):
        try:
            return datetime.strptime(s.title() if "%b" in fmt or "%B" in fmt else s, fmt).date()
        except ValueError:
            continue
    return None


def daterange(start: date, end: date, weekdays_only: bool = True) -> list[date]:
    out, d = [], start
    while d <= end:
        if not weekdays_only or d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def month_chunks(start: date, end: date) -> list[tuple[date, date]]:
    chunks, d = [], date(start.year, start.month, 1)
    while d <= end:
        nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
        chunks.append((max(d, start), min(nxt - timedelta(days=1), end)))
        d = nxt
    return chunks


def clean_text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()
