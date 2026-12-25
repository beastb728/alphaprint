"""Where the daily routine reads and writes.

Until the coordinator merges the dev stores, each collector writes its owner's dev store and the
routine mirrors market and filings data into its own working store, where signals and the paper
ledger run (they need prices, events and signals in one file). After the merge, set one variable:

  ALPHAPRINT_DAILY_STORE=data/store.duckdb

and every step uses that file (the mirror step then has nothing to do). Per-store overrides:

  ALPHAPRINT_DAILY_MARKET_STORE   default data/dev/market.duckdb
  ALPHAPRINT_DAILY_FILINGS_STORE  default data/dev/filings.duckdb
  ALPHAPRINT_DAILY_CRYPTO_STORE   default data/dev/crypto.duckdb
  ALPHAPRINT_DAILY_WORK_STORE     default data/dev/daily.duckdb (signals + paper ledger)
  ALPHAPRINT_DAILY_REPORTS        default data/reports/daily

Telegram: ALPHAPRINT_TELEGRAM_TOKEN and ALPHAPRINT_TELEGRAM_CHAT_ID, from the environment or the
git-ignored `.env` at the project root (the environment wins).
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from alphaprint.core import config

ENV_FILE = config.PROJECT_ROOT / ".env"


def read_env_file(path: Path) -> dict[str, str]:
    """KEY=VALUE lines; blank lines, comments and `export ` prefixes allowed; quotes stripped."""
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.removeprefix("export ").split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key.strip()] = value
    return out


def environment(env_file: Path | None = ENV_FILE,
                environ: Mapping[str, str] | None = None) -> dict[str, str]:
    """The process environment over the `.env` file."""
    merged = read_env_file(env_file) if env_file else {}
    merged.update(os.environ if environ is None else environ)
    return merged


@dataclass(frozen=True)
class DailyConfig:
    market_store: Path
    filings_store: Path
    crypto_store: Path
    work_store: Path
    reports_dir: Path
    telegram_token: str | None = None
    telegram_chat_id: str | None = None

    @property
    def merged(self) -> bool:
        return len({self.market_store, self.filings_store, self.crypto_store,
                    self.work_store}) == 1

    @property
    def runs_log(self) -> Path:
        return self.reports_dir / "runs.jsonl"

    @property
    def logs_dir(self) -> Path:
        return self.reports_dir / "logs"

    def report_path(self, day) -> Path:
        return self.reports_dir / f"{day.isoformat()}.md"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> DailyConfig:
        env = environment() if env is None else env
        dev = config.DATA_DIR / "dev"

        def path(key: str, default: Path) -> Path:
            value = env.get(key) or env.get("ALPHAPRINT_DAILY_STORE")
            return Path(value) if value else default

        reports = env.get("ALPHAPRINT_DAILY_REPORTS")
        return cls(
            market_store=path("ALPHAPRINT_DAILY_MARKET_STORE", dev / "market.duckdb"),
            filings_store=path("ALPHAPRINT_DAILY_FILINGS_STORE", dev / "filings.duckdb"),
            crypto_store=path("ALPHAPRINT_DAILY_CRYPTO_STORE", dev / "crypto.duckdb"),
            work_store=path("ALPHAPRINT_DAILY_WORK_STORE", dev / "daily.duckdb"),
            reports_dir=Path(reports) if reports else config.DATA_DIR / "reports" / "daily",
            telegram_token=env.get("ALPHAPRINT_TELEGRAM_TOKEN") or None,
            telegram_chat_id=env.get("ALPHAPRINT_TELEGRAM_CHAT_ID") or None,
        )
