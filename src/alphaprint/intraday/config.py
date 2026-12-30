"""Fixed settings of the intraday account and its two sessions (research/intraday/RULES.md)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date, time
from pathlib import Path
from zoneinfo import ZoneInfo

from alphaprint.core import config as core

DB_PATH = Path(os.environ.get("ALPHAPRINT_INTRADAY_DB", core.DATA_DIR / "dev" / "intraday.duckdb"))
MARKET_DB = core.DATA_DIR / "dev" / "market.duckdb"
FILINGS_DB = core.DATA_DIR / "dev" / "filings.duckdb"
REPORT_DIR = core.PROJECT_ROOT / "reports"

# The account (section 0.1).
START_CASH = 100_000.0
RISK_PCT = 0.005  # of equity at the start of the day
MAX_POSITION = 25_000.0
MAX_OPEN = 4
DAILY_LOSS_LIMIT = 1_500.0
MIN_RISK_PCT = 0.001  # a stop closer than 0.1% is treated as 0.1% when sizing

# Markets (section 0.4).
CRYPTO_COINS = ("BTC", "ETH", "SOL", "BNB", "XRP", "DOGE")
CRYPTO_MAJORS = frozenset({"BTC", "ETH"})
CRYPTO_START = date(2020, 1, 1)
CRYPTO_HOLDOUT_START = date(2025, 7, 1)  # section 0.6: run once, untouched by tuning
INDEX_ETF = "NIFTYBEES"
LIQUID_TURNOVER = 20 * 10_000_000.0  # Rs 20 crore median daily traded value


@dataclass(frozen=True)
class Session:
    market: str  # "india" | "crypto"
    tz: ZoneInfo
    open: time
    close: time
    flat: time  # every position is closed at the first bar starting at or after this time

    @property
    def open_min(self) -> int:
        return self.open.hour * 60 + self.open.minute

    @property
    def close_min(self) -> int:
        return self.close.hour * 60 + self.close.minute

    @property
    def flat_min(self) -> int:
        return self.flat.hour * 60 + self.flat.minute


INDIA = Session("india", core.IST, time(9, 15), time(15, 30), time(15, 15))
CRYPTO = Session("crypto", core.UTC, time(14, 30), time(21, 0), time(21, 0))
SESSIONS = {"india": INDIA, "crypto": CRYPTO}
