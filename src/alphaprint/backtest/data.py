"""Price, calendar and signal inputs for the backtest, read through the public Store API.

- `Calendar` maps public timestamps to fill dates exactly as `Store.next_open` does, without a
  query per signal.
- `PricePanel` holds wide (date x security) frames of unadjusted open/close, the share-count
  step on split and bonus ex-dates, and the trailing median daily traded value.
- `normalise_signals` turns `Store.signals()` rows or `SignalOutput`s into one frame.
"""

from __future__ import annotations

import bisect
import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

from alphaprint.core.config import IST, MARKET_OPEN
from alphaprint.core.models import SignalOutput
from alphaprint.core.store import Store
from alphaprint.core.timeutil import at_ist, to_ist

SIGNAL_COLUMNS = ["signal_code", "kind", "as_of", "isin", "symbol", "strength", "hold_days",
                  "expires_at", "reason", "event_ids", "run_id"]


def str_or_none(v: Any) -> str | None:
    """Pandas may hand back NaN or pd.NA for a missing string; normalise to None."""
    return v if isinstance(v, str) and v else None


def security_key(isin: Any, symbol: Any) -> str:
    """Positions are keyed by ISIN; a signal or bar without one falls back to the symbol."""
    if isinstance(isin, str) and isin:
        return isin
    if isinstance(symbol, str) and symbol:
        return f"SYM:{symbol}"
    raise ValueError("a security needs an isin or a symbol")


def _to_date(d: Any) -> date:
    return pd.Timestamp(d).date()


@dataclass
class Calendar:
    """Sorted trading days (from `Store.trading_days`, weekdays where no prices are loaded)."""

    days: list[date]

    @classmethod
    def from_store(cls, store: Store, start: date, end: date, exchange: str = "NSE") -> Calendar:
        return cls(list(store.trading_days(start, end, exchange)))

    def __post_init__(self) -> None:
        self.days = sorted(_to_date(d) for d in self.days)
        self._index = {d: i for i, d in enumerate(self.days)}

    def _extend_to(self, d: date) -> None:
        last = self.days[-1] if self.days else d - timedelta(days=1)
        added = False
        while last < d + timedelta(days=10):
            last += timedelta(days=1)
            if last.weekday() < 5:
                self.days.append(last)
                added = True
        if added:
            self._index = {x: i for i, x in enumerate(self.days)}

    def is_trading_day(self, d: date) -> bool:
        return d in self._index

    def next_day_after(self, d: date) -> date:
        """First trading day strictly after `d`."""
        if not self.days or d >= self.days[-1]:
            self._extend_to(d)
        return self.days[bisect.bisect_right(self.days, d)]

    def on_or_after(self, d: date) -> date:
        if d in self._index:
            return d
        return self.next_day_after(d)

    def fill_date(self, ts: datetime) -> date:
        """Date of `Store.next_open(ts)`: before 09:15 on a trading day -> that day; otherwise
        the next trading day."""
        t = to_ist(pd.Timestamp(ts).to_pydatetime())
        d = t.date()
        if d in self._index and t.time() < MARKET_OPEN:
            return d
        return self.next_day_after(d)

    def first_open_at_or_after(self, ts: datetime) -> date:
        """First trading day whose 09:15 open is at or after `ts` (used for expiries: a veto
        expiring at `ts` no longer applies to that day's open)."""
        t = to_ist(pd.Timestamp(ts).to_pydatetime())
        d = t.date()
        if d in self._index and t.time() <= MARKET_OPEN:
            return d
        return self.next_day_after(d)

    def offset(self, d: date, n: int) -> date:
        """The trading day `n` days after trading day `d` (d itself for n=0)."""
        d = self.on_or_after(d)
        i = self._index[d] + n
        while i >= len(self.days):
            self._extend_to(self.days[-1])
        return self.days[i]

    def count_between(self, a: date, b: date) -> int:
        """Trading days from a (exclusive) to b (inclusive)."""
        return bisect.bisect_right(self.days, b) - bisect.bisect_right(self.days, a)

    def between(self, start: date, end: date) -> list[date]:
        lo = bisect.bisect_left(self.days, start)
        hi = bisect.bisect_right(self.days, end)
        return self.days[lo:hi]


@dataclass
class PricePanel:
    """Wide price frames indexed by trade date, one column per security key.

    open/close are unadjusted (what you would actually trade at). `step` is the share-count
    divisor on a split or bonus ex-date: a 1:5 split gives 0.2 on its ex-date, so a holding of
    100 shares becomes 100 / 0.2 = 500. `med_value` is the median daily traded value (rupees)
    over the previous `adv_window` bars, excluding the day itself (point in time).
    """

    open: pd.DataFrame
    close: pd.DataFrame
    value: pd.DataFrame
    step: pd.DataFrame
    med_value: pd.DataFrame
    adj_open: pd.DataFrame = field(default_factory=pd.DataFrame)  # split/bonus adjusted
    adj_close: pd.DataFrame = field(default_factory=pd.DataFrame)
    symbols: dict[str, str] = field(default_factory=dict)
    symbol_to_key: dict[str, str] = field(default_factory=dict)
    dividends: dict[tuple[str, date], float] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> PricePanel:
        e = pd.DataFrame()
        return cls(e, e, e, e, e)

    @classmethod
    def load(cls, store: Store, start: date, end: date, isins: Sequence[str] = (),
             symbols: Sequence[str] = (), exchange: str = "NSE",
             series: Sequence[str] | None = None, adv_window: int = 60,
             adv_min_bars: int = 10, with_dividends: bool = True) -> PricePanel:
        frames = []
        isins = sorted({i for i in isins if i})
        symbols = sorted({s for s in symbols if s})
        if isins:
            frames.append(store.prices(start, end, isins=isins, exchange=exchange,
                                       series=series, adjusted=True))
        if symbols:
            frames.append(store.prices(start, end, symbols=symbols, exchange=exchange,
                                       series=series, adjusted=True))
        frames = [f for f in frames if not f.empty]
        if not frames:
            return cls.empty()
        df = pd.concat(frames, ignore_index=True)
        panel = cls.from_adjusted_bars(df, adv_window=adv_window, adv_min_bars=adv_min_bars)
        if with_dividends:
            panel.dividends = load_dividends(store, start, end, list(panel.open.columns))
        return panel

    @classmethod
    def from_adjusted_bars(cls, df: pd.DataFrame, adv_window: int = 60,
                           adv_min_bars: int = 10) -> PricePanel:
        """Build from `Store.prices(adjusted=True)` rows (which carry `adj_factor`)."""
        df = df.copy()
        df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
        df["key"] = [security_key(i, s) for i, s in zip(df["isin"], df["symbol"], strict=True)]
        adj = df["adj_factor"].astype(float).fillna(1.0)
        df["raw_open"] = df["open"].astype(float) / adj
        df["raw_close"] = df["close"].astype(float) / adj
        raw_volume = df["volume"].astype(float) * adj
        approx = df["raw_close"] * raw_volume
        if "turnover" in df.columns:
            turnover = pd.to_numeric(df["turnover"], errors="coerce")
            ratio = turnover / approx
            # Use the exchange's turnover only when it is plainly in rupees.
            df["value"] = np.where(ratio.between(1 / 3, 3), turnover, approx)
        else:
            df["value"] = approx
        # One bar per security and day: the series with the most volume.
        df = (df.assign(_vol=df["volume"].fillna(0))
                .sort_values(["key", "trade_date", "_vol"], ascending=[True, True, False])
                .drop_duplicates(["key", "trade_date"], keep="first"))
        df["adj"] = adj.loc[df.index]
        df = df.sort_values(["key", "trade_date"])
        prev_adj = df.groupby("key")["adj"].shift(1)
        df["step"] = (prev_adj / df["adj"]).fillna(1.0)

        def wide(col: str) -> pd.DataFrame:
            w = df.pivot(index="trade_date", columns="key", values=col)
            w.index = pd.Index(w.index, name="trade_date")
            return w.sort_index()

        value = wide("value")
        med = value.rolling(adv_window, min_periods=adv_min_bars).median().shift(1)
        symbols = df.groupby("key")["symbol"].last().to_dict()
        sym_to_key = {s: k for k, s in df.sort_values("trade_date")[["key", "symbol"]]
                      .itertuples(index=False)}
        return cls(open=wide("raw_open"), close=wide("raw_close"), value=value,
                   step=wide("step").fillna(1.0), med_value=med,
                   adj_open=wide("open").astype(float), adj_close=wide("close").astype(float),
                   symbols=symbols, symbol_to_key=sym_to_key)

    # -- lookups -----------------------------------------------------------------------------
    def _get(self, frame: pd.DataFrame, key: str, d: date) -> float | None:
        if key not in frame.columns or d not in frame.index:
            return None
        v = frame.at[d, key]
        return None if pd.isna(v) else float(v)

    def open_on(self, key: str, d: date) -> float | None:
        return self._get(self.open, key, d)

    def close_on(self, key: str, d: date) -> float | None:
        return self._get(self.close, key, d)

    def has_bar(self, key: str, d: date) -> bool:
        return self.close_on(key, d) is not None

    def step_on(self, key: str, d: date) -> float:
        v = self._get(self.step, key, d)
        return 1.0 if v is None else v

    def median_value(self, key: str, d: date) -> float | None:
        return self._get(self.med_value, key, d)

    def last_close_before(self, key: str, d: date) -> tuple[date, float] | None:
        if key not in self.close.columns:
            return None
        s = self.close[key]
        s = s[(s.index < d) & s.notna()]
        if s.empty:
            return None
        return s.index[-1], float(s.iloc[-1])

    def resolve_key(self, isin: Any, symbol: Any) -> str:
        key = security_key(isin, symbol)
        if key.startswith("SYM:") and symbol in self.symbol_to_key:
            return self.symbol_to_key[symbol]
        return key


def load_dividends(store: Store, start: date, end: date,
                   keys: Sequence[str]) -> dict[tuple[str, date], float]:
    """Cash dividends per share (rupees) by (isin, ex_date). The Store has no reader for
    corporate actions, so this is a plain read-only query."""
    isins = [k for k in keys if not k.startswith("SYM:")]
    if not isins:
        return {}
    rows = store.con.execute(
        "SELECT isin, ex_date, sum(amount) FROM corporate_actions "
        "WHERE lower(action_type) = 'dividend' AND amount IS NOT NULL AND amount > 0 "
        "AND ex_date BETWEEN ? AND ? AND list_contains(?::VARCHAR[], isin) GROUP BY ALL",
        [start, end, isins]).fetchall()
    return {(r[0], _to_date(r[1])): float(r[2]) for r in rows}


def normalise_signals(signals: pd.DataFrame | Iterable[SignalOutput] | None,
                      asset_class: str | None = "in_equity") -> pd.DataFrame:
    """One frame with SIGNAL_COLUMNS, tz-aware IST timestamps, duplicates across runs removed.
    Keeps only signals of `asset_class` (default Indian equities; None keeps all), so a
    market-wide crypto throttle never cuts stock exposure."""
    if signals is None:
        return pd.DataFrame(columns=SIGNAL_COLUMNS)
    if isinstance(signals, pd.DataFrame):
        df = signals.copy()
        if asset_class and "asset_class" in df.columns:
            df = df[df["asset_class"].fillna("in_equity").astype(str) == asset_class]
    else:
        rows = []
        for s in signals:
            if asset_class and str(getattr(s, "asset_class", "in_equity")) != asset_class:
                continue
            rows.append({"signal_code": s.signal_code, "kind": s.kind.value, "as_of": s.as_of,
                         "isin": s.isin, "symbol": s.symbol, "strength": s.strength,
                         "hold_days": s.hold_days, "expires_at": s.expires_at,
                         "reason": s.reason, "event_ids": list(s.event_ids), "run_id": None})
        df = pd.DataFrame(rows, columns=SIGNAL_COLUMNS)
    for col in SIGNAL_COLUMNS:
        if col not in df.columns:
            df[col] = None
    df = df[SIGNAL_COLUMNS].copy()
    if df.empty:
        return df
    df["kind"] = df["kind"].astype(str).str.lower()
    df["as_of"] = pd.to_datetime(df["as_of"], utc=True).dt.tz_convert(IST)
    df["expires_at"] = pd.to_datetime(df["expires_at"], utc=True).dt.tz_convert(IST)
    df["strength"] = pd.to_numeric(df["strength"], errors="coerce").fillna(1.0)
    df["hold_days"] = pd.to_numeric(df["hold_days"], errors="coerce")
    df["isin"] = [str_or_none(v) for v in df["isin"]]
    df["symbol"] = [str_or_none(v) for v in df["symbol"]]
    df["isin"] = df["isin"].astype(object)
    df["symbol"] = df["symbol"].astype(object)
    df["event_ids"] = df["event_ids"].map(
        lambda v: json.loads(v) if isinstance(v, str) else (list(v) if v is not None else []))
    df["_isin"] = df["isin"].fillna("")
    df["_sym"] = df["symbol"].fillna("")
    df = (df.sort_values(["as_of", "signal_code", "kind", "_isin", "_sym"])
            .drop_duplicates(["signal_code", "kind", "_isin", "_sym", "as_of"], keep="first")
            .drop(columns=["_isin", "_sym"])
            .reset_index(drop=True))
    return df


def fill_time(d: date) -> datetime:
    return at_ist(d, MARKET_OPEN)
