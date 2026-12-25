"""Download-once helpers shared by the crypto collectors.

Every byte fetched is kept with `save_raw` and every network fetch is logged with
`Store.log_fetch`. Immutable files (a finished month or day in the Binance archive) are re-read
from disk when a raw copy already exists, so a backfill can be re-run without the network.
"""

from __future__ import annotations

import io
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from alphaprint.core import config
from alphaprint.core.http import Fetcher, FetchError
from alphaprint.core.raw import safe_key, save_raw
from alphaprint.core.store import Store
from alphaprint.core.timeutil import now_ist

CRYPTO_INTERVALS = {
    "data-api.binance.vision": 0.25,  # 6,000 weight/min allowed; klines cost 2: far below
    "data.binance.vision": 0.1,  # static S3/CloudFront archive
    "s3-ap-northeast-1.amazonaws.com": 0.2,  # archive listings
    "www.deribit.com": 0.25,  # public API, no key
    "history.deribit.com": 0.25,
}


def make_fetcher() -> Fetcher:
    return Fetcher(default_interval=0.5, timeout=60.0, retries=3, intervals=CRYPTO_INTERVALS)


def find_raw(source: str, key: str, ext: str, root: Path | None = None) -> Path | None:
    """Latest saved raw copy of `key` from `source`, if any."""
    base = (root or config.RAW_DIR) / safe_key(source)
    if not base.exists():
        return None
    hits = sorted(base.glob(f"*/*/*/{safe_key(key)}.{ext.lstrip('.')}"))
    return hits[-1] if hits else None


@dataclass(slots=True)
class Got:
    content: bytes | None  # None when the remote file does not exist (404)
    fetched_at: datetime
    raw_path: Path | None
    from_cache: bool


class RawFetcher:
    """Fetch-or-reuse with raw snapshots and fetch logging."""

    def __init__(self, store: Store | None, fetcher: Fetcher | None = None,
                 raw_root: Path | None = None, offline: bool = False):
        self.store = store
        self._fetcher = fetcher
        self.raw_root = raw_root
        self.offline = offline
        self.network_fetches = 0

    @property
    def fetcher(self) -> Fetcher:
        if self._fetcher is None:
            self._fetcher = make_fetcher()
        return self._fetcher

    def get(self, source: str, key: str, url: str, ext: str, *, params: dict | None = None,
            reuse: bool = False, log_rows: int | None = None) -> Got:
        if reuse or self.offline:
            path = find_raw(source, key, ext, self.raw_root)
            if path is not None:
                return Got(path.read_bytes(), now_ist(), path, True)
            if self.offline:
                return Got(None, now_ist(), None, True)
        fetched_at = now_ist()
        try:
            res = self.fetcher.get(url, params=params)
        except FetchError as exc:
            if self.store is not None:
                status = "missing" if exc.status == 404 else "error"
                self.store.log_fetch(source, key, status, error=str(exc)[:500],
                                     fetched_at=fetched_at)
            if exc.status == 404:
                return Got(None, fetched_at, None, False)
            raise
        self.network_fetches += 1
        path, digest = save_raw(source, key, res.content, ext, fetched_at=fetched_at,
                                root=self.raw_root)
        if self.store is not None:
            self.store.log_fetch(source, key, "ok", rows=log_rows, raw_path=path,
                                 sha256=digest, fetched_at=fetched_at)
        return Got(res.content, fetched_at, path, False)


def unzip_single(content: bytes) -> bytes:
    """The one CSV inside a Binance archive zip."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        if not names:
            return b""
        return zf.read(names[0])
