"""Builders for synthetic events and prices, written through the public Store API only."""

from __future__ import annotations

import itertools
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from alphaprint.core.models import Event, EventType
from alphaprint.signals.params import SignalParams
from alphaprint.signals.registry import run_signals

ISIN = "INE000A01011"
SYM = "ABC"
ISIN2 = "INE111B01022"
SYM2 = "XYZ"

_counter = itertools.count()


def weekdays(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def add_prices(store, closes, start=date(2023, 1, 2), volume=100_000, symbol=SYM, isin=ISIN,
               exchange="NSE", series="EQ", skip: set[date] | None = None) -> list[date]:
    """One bar per weekday from `start` (minus `skip` holidays), close as given."""
    days = [d for d in weekdays(start, len(closes) + len(skip or ())) if d not in (skip or set())]
    days = days[:len(closes)]
    vols = volume if isinstance(volume, list) else [volume] * len(closes)
    df = pd.DataFrame({
        "exchange": exchange, "trade_date": days, "symbol": symbol, "series": series,
        "isin": isin, "open": closes, "high": closes, "low": closes, "close": closes,
        "volume": vols,
    })
    store.upsert_prices(df)
    return days


def add_mcap(store, shares: float, day: date = date(2023, 1, 2), isin=ISIN, symbol=SYM,
             close: float = 100.0) -> None:
    """One `mkt_market_cap` sample, as the market collector writes it."""
    from alphaprint.engine.market.mcap import ensure_schema

    ensure_schema(store.con)
    store.con.execute(
        "INSERT OR REPLACE INTO mkt_market_cap (trade_date, symbol, series, isin, shares, close, "
        "market_cap, market_cap_cr, source) VALUES (?, ?, 'EQ', ?, ?, ?, ?, ?, 'test')",
        [day, symbol, isin, int(shares), close, shares * close, shares * close / 1e7])


def path(*legs: tuple[int, float, float]) -> list[float]:
    """Piecewise geometric path: each leg is (n_bars, from_price, to_price)."""
    out: list[float] = []
    for n, a, b in legs:
        out.extend(list(np.geomspace(a, b, n)))
    return out


def zigzag(n: int, level: float, amp: float) -> list[float]:
    """Alternating +amp/-amp daily moves: daily vol about amp."""
    out, p = [], level
    for i in range(n):
        p = p * (1 + amp) if i % 2 == 0 else p / (1 + amp)
        out.append(p)
    return out


def make_event(event_type: EventType, payload: dict, public: datetime, *, isin=ISIN,
               symbol=SYM, source="test", event_date: date | None = None,
               key: str | None = None) -> Event:
    return Event(
        source=source, event_type=event_type,
        natural_key=key or f"{event_type}-{next(_counter)}",
        event_date=event_date or public.date(), first_public_at=public, fetched_at=public,
        payload=payload, isin=isin, symbol=symbol)


def insider_buy(public: datetime, value=1_600_000, qty=20_000, person="Promoter One",
                category="promoter", mode="market", txn="buy", **kw) -> Event:
    payload = {"person_name": person, "person_category": category, "txn_type": txn,
               "mode": mode, "quantity": qty, "value_inr": value}
    payload.update(kw.pop("extra", {}))
    return make_event(EventType.INSIDER_TRADE, payload, public, **kw)


def pledge(public: datetime, action="creation", shares=100_000, **kw) -> Event:
    payload = {"promoter_name": "Promoter One", "action": action, "shares": shares}
    payload.update(kw.pop("extra", {}))
    return make_event(EventType.PLEDGE, payload, public, **kw)


def run(store, start: date, end: date, codes=None, params: dict | None = None):
    return run_signals(store, start, end, codes=codes,
                       params=SignalParams.from_dict(params) if params else None)

