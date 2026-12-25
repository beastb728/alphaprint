"""Raw snapshots: every byte a collector downloads is kept, so parsers can be re-run later.

Layout: <RAW_DIR>/<source>/<YYYY>/<MM>/<DD>/<key>.<ext>, dated by fetch time (IST).
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime
from pathlib import Path

from alphaprint.core import config
from alphaprint.core.timeutil import now_ist, to_ist

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_key(key: str) -> str:
    return _SAFE.sub("_", key).strip("_")[:180] or "blank"


def raw_path(source: str, key: str, ext: str, fetched_at: datetime | None = None,
             root: Path | None = None) -> Path:
    ts = to_ist(fetched_at) if fetched_at else now_ist()
    base = (root or config.RAW_DIR) / safe_key(source) / f"{ts:%Y}" / f"{ts:%m}" / f"{ts:%d}"
    return base / f"{safe_key(key)}.{ext.lstrip('.')}"


def save_raw(source: str, key: str, content: bytes, ext: str,
             fetched_at: datetime | None = None, root: Path | None = None) -> tuple[Path, str]:
    """Write the snapshot and return (path, sha256). Existing files are not overwritten."""
    path = raw_path(source, key, ext, fetched_at, root)
    path.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(content).hexdigest()
    if not path.exists():
        path.write_bytes(content)
    return path, digest
