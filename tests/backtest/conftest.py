"""Synthetic markets for backtest tests, built only through the public Store API."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import pytest

from alphaprint.backtest.costs import NoSlippage
from alphaprint.backtest.engine import BacktestConfig
from alphaprint.core.models import SignalKind, SignalOutput

HOLIDAY = date(2026, 2, 17)  # a Tuesday with no bars


def weekdays(start: date, end: date, skip: tuple[date, ...] = (HOLIDAY,)) -> list[date]:
    out, d = [], start
    while d <= end:
        if d.weekday() < 5 and d not in skip:
            out.append(d)
        d += timedelta(days=1)
    return out


DAYS = weekdays(date(2026, 1, 1), date(2026, 4, 30))


def isin_for(symbol: str) -> str:
    return f"INE{symbol[:3]:<3}01011".replace(" ", "X")


def add_stock(store, symbol: str, days=None, base: float = 100.0, drift: float = 0.001,
              volume: int = 1_000_000, gap: float = 0.002, price_fn=None,
              isin: str | None = None) -> str:
    """Bars with open = base * (1 + drift)^i and close = open * (1 + gap) unless `price_fn`
    gives (open, close) for (i, day)."""
    days = DAYS if days is None else days
    isin = isin or isin_for(symbol)
    rows = []
    for i, d in enumerate(days):
        if price_fn:
            o, c = price_fn(i, d)
        else:
            o = base * (1 + drift) ** i
            c = o * (1 + gap)
        rows.append({"exchange": "NSE", "trade_date": d, "symbol": symbol, "series": "EQ",
                     "isin": isin, "open": o, "high": max(o, c), "low": min(o, c), "close": c,
                     "volume": volume, "turnover": c * volume, "delivery_qty": volume // 2})
    store.upsert_prices(pd.DataFrame(rows))
    return isin


def sig(code: str, kind: str, as_of, symbol: str | None = None, **kw) -> SignalOutput:
    return SignalOutput(signal_code=code, kind=SignalKind(kind), as_of=as_of,
                        reason=kw.pop("reason", f"{code} test"),
                        isin=isin_for(symbol) if symbol else None, symbol=symbol, **kw)


def config(**kw) -> BacktestConfig:
    base = {"initial_capital": 1_000_000.0, "max_positions": 4, "max_weight": 0.25,
            "adv_cap": 1.0, "min_trade_value": 0.0, "slippage": NoSlippage()}
    base.update(kw)
    return BacktestConfig(**base)


@pytest.fixture
def market(store):
    """Four liquid stocks on DAYS (holiday on 2026-02-17)."""
    for i, s in enumerate(["AAA", "BBB", "CCC", "DDD"]):
        add_stock(store, s, base=100.0 + 10 * i, drift=0.001 * (i + 1))
    return store


def open_px(store, symbol: str, d: date) -> float:
    df = store.prices(d, d, symbols=[symbol])
    return float(df["open"].iloc[0])


def close_px(store, symbol: str, d: date) -> float:
    df = store.prices(d, d, symbols=[symbol])
    return float(df["close"].iloc[0])
