"""Fake dev stores and side effects for the daily routine: no network, no real stores."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from alphaprint.core.models import Event, EventType, SignalKind, SignalOutput
from alphaprint.core.store import Store
from alphaprint.core.timeutil import ist
from alphaprint.daily.config import DailyConfig
from alphaprint.daily.runner import Deps

HOLIDAY = date(2026, 3, 3)  # a Tuesday listed in mkt_holidays
RUN_DAY = date(2026, 3, 5)  # Thursday
SYMBOLS = ("AAA", "BBB")


def isin_for(symbol: str) -> str:
    return f"INE{symbol}01011"


def weekdays(start: date, end: date) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d != HOLIDAY:
            out.append(d)
        d += timedelta(days=1)
    return out


def bars(days: list[date]) -> pd.DataFrame:
    rows = []
    for symbol in SYMBOLS:
        for i, d in enumerate(days):
            o = 100.0 + i
            rows.append({"exchange": "NSE", "trade_date": d, "symbol": symbol, "series": "EQ",
                         "isin": isin_for(symbol), "open": o, "high": o + 2, "low": o - 1,
                         "close": o + 1, "volume": 1_000_000, "turnover": (o + 1) * 1e6})
    return pd.DataFrame(rows)


def event(n: int, source: str, day: date) -> Event:
    return Event(source=source, event_type=EventType.BULK_DEAL, natural_key=f"{source}-{n}",
                 isin=isin_for("AAA"), symbol="AAA", exchange="NSE", event_date=day,
                 first_public_at=ist(day.year, day.month, day.day, 21),
                 fetched_at=ist(day.year, day.month, day.day, 21, 30), pit_estimated=True,
                 payload={"n": n, "client_name": "X", "side": "BUY", "quantity": 1, "price": 1.0})


def make_market(path: Path, through: date = RUN_DAY - timedelta(days=1)) -> Path:
    with Store(path) as s:
        s.upsert_prices(bars(weekdays(date(2026, 1, 1), through)))
        s.con.execute("CREATE TABLE mkt_holidays (holiday DATE PRIMARY KEY, description "
                      "VARCHAR)")
        s.con.execute("INSERT INTO mkt_holidays VALUES (?, 'test holiday')", [HOLIDAY])
        s.upsert_events([event(1, "nse_deals", date(2026, 3, 2))])
    return path


def make_filings(path: Path) -> Path:
    with Store(path) as s:
        s.upsert_events([event(1, "bse_ann", date(2026, 3, 2)),
                         event(2, "bse_ann", date(2026, 3, 4))])
        s.con.execute("CREATE TABLE flg_refdata (code VARCHAR)")
        s.con.execute("INSERT INTO flg_refdata VALUES ('500325')")
    return path


def make_crypto(path: Path) -> Path:
    with Store(path) as s:
        s.con.execute("CREATE TABLE cx_klines_daily (symbol VARCHAR, day DATE)")
    return path


def sig(symbol: str, as_of: datetime, code: str = "S1") -> SignalOutput:
    return SignalOutput(signal_code=code, kind=SignalKind.LONG_ENTRY, as_of=as_of,
                        reason=f"{code} test entry", isin=isin_for(symbol), symbol=symbol,
                        hold_days=3)


class FakeCollectors:
    """Stands in for the collector subprocesses: appends a day's rows to the right store."""

    def __init__(self, cfg: DailyConfig, fail: tuple[str, ...] = ()):
        self.cfg = cfg
        self.fail = fail
        self.calls: list[list[str]] = []

    def __call__(self, args, env, log_path, timeout):
        self.calls.append(list(args))
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("fake collector output\n")
        name = "crypto" if args[0] == "crypto" else args[1]
        assert env["ALPHAPRINT_STORE"] == args[args.index("--store") + 1]
        assert not any(k.startswith("ALPHAPRINT_TELEGRAM") for k in env)
        if name in self.fail:
            return 1, "Traceback ...\nFetchError: HTTP 503 from upstream"
        day = self.day
        if name == "market":
            with Store(self.cfg.market_store) as s:
                s.upsert_prices(bars(weekdays(date(2026, 1, 1), day)))
                s.upsert_events([event(10 + day.day, "nse_deals", day)])
        elif name == "filings":
            with Store(self.cfg.filings_store) as s:
                s.upsert_events([event(10 + day.day, "bse_ann", day)])
        else:
            with Store(self.cfg.crypto_store) as s:
                s.con.execute("INSERT INTO cx_klines_daily VALUES ('BTCUSDT', ?)", [day])
        return 0, "done"

    day = RUN_DAY


class FakeTelegram:
    def __init__(self, error: Exception | None = None):
        self.sent: list[tuple[str, str, str]] = []
        self.error = error

    def __call__(self, token, chat_id, text):
        if self.error:
            raise self.error
        self.sent.append((token, chat_id, text))
        return 1


@pytest.fixture
def cfg(tmp_path) -> DailyConfig:
    dev = tmp_path / "dev"
    return DailyConfig(
        market_store=make_market(dev / "market.duckdb"),
        filings_store=make_filings(dev / "filings.duckdb"),
        crypto_store=make_crypto(dev / "crypto.duckdb"),
        work_store=dev / "daily.duckdb",
        reports_dir=tmp_path / "reports" / "daily",
    )


@pytest.fixture
def no_signals(monkeypatch):
    """Signals step returns nothing (the real registry is tested by the signals workstream)."""
    from alphaprint.signals import registry

    monkeypatch.setattr(registry, "run_signals", lambda store, start, end, **kw: [])


def make_deps(cfg: DailyConfig, day: date = RUN_DAY, fail: tuple[str, ...] = (),
              backfill: bool = False, telegram: FakeTelegram | None = None,
              hour: int = 21) -> tuple[Deps, FakeCollectors, FakeTelegram]:
    collectors = FakeCollectors(cfg, fail)
    collectors.day = day
    tg = telegram or FakeTelegram()
    deps = Deps(run_command=collectors, backfill_running=lambda: backfill, send=tg,
                now=lambda: ist(day.year, day.month, day.day, hour, 30))
    return deps, collectors, tg
