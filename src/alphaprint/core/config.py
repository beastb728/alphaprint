"""Paths, timezone and market hours shared by every workstream.

Override locations with environment variables:
  ALPHAPRINT_DATA_DIR  root for raw snapshots and the store (default: <project>/data)
  ALPHAPRINT_STORE     path of the DuckDB store file (default: <data dir>/store.duckdb)
  ALPHAPRINT_LOCK_DIR  per-host pacing lock files shared by all collector processes
                 (default: <data dir>/locks)
"""

from __future__ import annotations

import os
from datetime import time
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
UTC = ZoneInfo("UTC")

PROJECT_ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = Path(os.environ.get("ALPHAPRINT_DATA_DIR", PROJECT_ROOT / "data"))
RAW_DIR = DATA_DIR / "raw"
STORE_PATH = Path(os.environ.get("ALPHAPRINT_STORE", DATA_DIR / "store.duckdb"))
LOCK_DIR = Path(os.environ.get("ALPHAPRINT_LOCK_DIR", DATA_DIR / "locks"))
# DuckDB's own default is 80% of RAM, which starves other jobs (a long backfill) on a laptop;
# larger operations spill to disk instead.
DUCKDB_MEMORY = os.environ.get("ALPHAPRINT_DUCKDB_MEMORY", "2GB")

# NSE/BSE cash market hours (IST).
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)
