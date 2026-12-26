"""Shared machinery for the signals: a point-in-time view of events, a run context with cached
price histories and a trading calendar, and helpers for keys, dedupe and outputs.

Point-in-time discipline:
- Events are read once per signal with `Store.events(as_of=run_end, ...)` and then only exposed
  through `PitEvents.visible(as_of=...)`, which drops anything public after `as_of`.
- A daily bar counts as public from `PriceParams.bar_public_hour` on its trade date, so a signal
  at 11:00 sees only the previous session's bar. `RunContext.bars(key, as_of)` applies the rule.
- Every output's `as_of` is at least the latest `first_public_at` of the events it cites;
  `make_output` raises if not.
"""

from __future__ import annotations

import bisect
import itertools
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any, Protocol

import pandas as pd

from alphaprint.core.config import MARKET_CLOSE
from alphaprint.core.models import SignalKind, SignalOutput
from alphaprint.core.store import Store
from alphaprint.core.timeutil import at_ist, require_aware, to_ist
from alphaprint.signals.params import SignalParams

EOD = time(23, 59, 59)


class PitViolation(AssertionError):
    """A signal tried to cite an event that was not public at its as_of."""


# -- small converters ----------------------------------------------------------------------------
def py_ts(value: Any) -> datetime:
    """pandas/py timestamp -> aware datetime in IST."""
    if isinstance(value, pd.Timestamp):
        value = value.to_pydatetime()
    return to_ist(value)


def as_date(value: Any) -> date | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, pd.Timestamp):
        return value.date()
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def num(value: Any) -> float | None:
    """Payload number -> float; strings with commas are accepted; junk -> None."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return None if isinstance(value, float) and math.isnan(value) else float(value)
    try:
        return float(str(value).replace(",", "").strip())
    except ValueError:
        return None


def norm(value: Any) -> str:
    return str(value).strip().lower() if value is not None else ""


def run_bounds(start: date, end: date) -> tuple[datetime, datetime]:
    """A run over calendar dates covers start 00:00 IST to end 23:59:59 IST."""
    return at_ist(start, time(0, 0)), at_ist(end, EOD)


# -- security keys -------------------------------------------------------------------------------
class SecurityResolver:
    """Maps symbols to ISINs so NSE (symbol-only) and BSE (ISIN) rows of one stock share a key.

    The mapping is identity data, not return information, so using today's mapping is fine.
    """

    def __init__(self) -> None:
        self._sym_to_isin: dict[str, str] = {}
        self._isin_to_sym: dict[str, str] = {}

    def learn(self, isin: Any, symbol: Any) -> None:
        if isinstance(isin, str) and isin and isinstance(symbol, str) and symbol:
            self._sym_to_isin.setdefault(symbol.upper(), isin)
            self._isin_to_sym.setdefault(isin, symbol.upper())

    def key(self, isin: Any, symbol: Any) -> str | None:
        if isinstance(isin, str) and isin:
            return isin
        if isinstance(symbol, str) and symbol:
            return self._sym_to_isin.get(symbol.upper(), f"SYM:{symbol.upper()}")
        return None

    def symbol(self, key: str) -> str | None:
        if key.startswith("SYM:"):
            return key[4:]
        return self._isin_to_sym.get(key)

    @staticmethod
    def isin(key: str) -> str | None:
        return None if key.startswith("SYM:") else key


# -- point-in-time event view --------------------------------------------------------------------
class PitEvents:
    """Events fetched through `Store.events(as_of=...)`, exposed only as of a moment."""

    def __init__(self, df: pd.DataFrame, resolver: SecurityResolver):
        df = df.copy()
        if df.empty:
            extra = [c for c in ("key", "fpa") if c not in df.columns]
            df = pd.DataFrame(columns=[*df.columns, *extra])
        else:
            if "key" not in df.columns:
                df["key"] = [resolver.key(i, s)
                             for i, s in zip(df["isin"], df["symbol"], strict=True)]
            if "fpa" not in df.columns:
                df["fpa"] = [py_ts(t) for t in df["first_public_at"]]
            df = df.sort_values(["fpa", "event_id"], kind="mergesort").reset_index(drop=True)
        self.df = df
        self._by_key: dict[str, pd.DataFrame] = (
            {k: g for k, g in df.groupby("key", sort=False)} if not df.empty else {}
        )

    def __len__(self) -> int:
        return len(self.df)

    def triggers(self, start: datetime, end: datetime) -> pd.DataFrame:
        """Events that became public inside [start, end]."""
        if self.df.empty:
            return self.df
        mask = (self.df["fpa"] >= start) & (self.df["fpa"] <= end)
        return self.df[mask]

    def visible(self, as_of: datetime, key: str | None = None,
                since: datetime | None = None) -> pd.DataFrame:
        """Events public at or before `as_of` (and after `since`), optionally for one stock."""
        require_aware(as_of, "as_of")
        df = self._by_key.get(key, self.df.iloc[0:0]) if key is not None else self.df
        if df.empty:
            return df
        mask = df["fpa"] <= as_of
        if since is not None:
            mask &= df["fpa"] > since
        return df[mask]


# -- dedupe across sources -----------------------------------------------------------------------
def _norm_field(value: Any) -> Any:
    if isinstance(value, list | dict):
        return json.dumps(value, sort_keys=True, default=str)
    n = num(value)
    return round(n, 4) if n is not None else norm(value)


def dedupe(df: pd.DataFrame, fields_: Sequence[str],
           with_date: bool = True) -> pd.DataFrame:
    """Collapse the same fact reported by several sources (NSE and BSE) to its earliest copy.

    The identity is the stock key, the normalised payload `fields_` and, if `with_date`, the
    event date. The kept row gets `event_ids`: the ids of every copy that was public by then.
    """
    if df.empty:
        out = df.copy()
        out["event_ids"] = pd.Series(dtype=object)
        return out

    df = df.sort_values(["fpa", "event_id"], kind="mergesort")
    payloads = [p or {} for p in df["payload"]]
    dates = [as_date(d) for d in df["event_date"]] if with_date else [None] * len(df)
    idents = [repr((k, *(_norm_field(p.get(f)) for f in fields_), d))
              for k, p, d in zip(df["key"], payloads, dates, strict=True)]
    keyed = df.assign(_ident=idents)
    first = keyed.drop_duplicates("_ident", keep="first").copy()
    merged: dict[str, list[str]] = {}
    dups = keyed[keyed["_ident"].duplicated(keep=False)]
    for ident, group in dups.groupby("_ident", sort=False):
        t0 = group["fpa"].iloc[0]
        merged[ident] = [e for e, t in zip(group["event_id"], group["fpa"], strict=True)
                         if t <= t0]
    first["event_ids"] = [merged.get(i, [e])
                          for i, e in zip(first["_ident"], first["event_id"], strict=True)]
    return first.drop(columns="_ident").reset_index(drop=True)


# -- calendar ------------------------------------------------------------------------------------
MAX_CLOSED_WEEKDAYS = 5  # NSE never shuts for a full trading week; a longer hole is missing data


def fill_calendar_gaps(days: Sequence[date]) -> list[date]:
    """Fill holes of more than MAX_CLOSED_WEEKDAYS missing weekdays with weekdays: a store
    backfilled in pieces should not make "5 sessions later" jump across months."""
    out: list[date] = []
    for prev, cur in itertools.pairwise(days):
        out.append(prev)
        gap = []
        d = prev + timedelta(days=1)
        while d < cur:
            if d.weekday() < 5:
                gap.append(d)
            d += timedelta(days=1)
        if len(gap) > MAX_CLOSED_WEEKDAYS:
            out.extend(gap)
    if days:
        out.append(days[-1])
    return out


# -- run context ---------------------------------------------------------------------------------
@dataclass
class RunContext:
    store: Store
    start: datetime
    end: datetime
    params: SignalParams = field(default_factory=SignalParams)
    resolver: SecurityResolver = field(default_factory=SecurityResolver)
    _bars: dict[str, pd.DataFrame] = field(default_factory=dict)
    _calendar: list[date] | None = None
    _mcap: dict[str, tuple[list[date], list[float | None], list[float | None]]] | None = None

    def __post_init__(self) -> None:
        require_aware(self.start, "start")
        require_aware(self.end, "end")
        if self.end < self.start:
            raise ValueError("run end is before run start")
        self._learn_securities()

    @classmethod
    def for_dates(cls, store: Store, start: date, end: date,
                  params: SignalParams | None = None) -> RunContext:
        s, e = run_bounds(start, end)
        return cls(store=store, start=s, end=e, params=params or SignalParams())

    def _learn_securities(self) -> None:
        try:
            rows = self.store.con.execute(
                "SELECT isin, symbol FROM securities WHERE isin IS NOT NULL").fetchall()
        except Exception:  # noqa: BLE001 - an empty or foreign store simply has no mapping
            rows = []
        for isin, symbol in rows:
            self.resolver.learn(isin, symbol)
        # Events that carry both identifiers fill gaps (read through the point-in-time API; only
        # the identifiers are read, in SQL, so large stores fit in memory).
        for isin, symbol in self.store.identifier_pairs(self.end):
            self.resolver.learn(isin, symbol)

    # -- events ---------------------------------------------------------------------------------
    def events(self, types: Sequence[str], lookback_cal_days: int) -> PitEvents:
        """Events of `types` public by the run end and after `start - lookback_cal_days`."""
        since = self.start - timedelta(days=lookback_cal_days)
        df = self.store.events(as_of=self.end, types=list(types), since=since,
                               drop_payload_keys=("raw",))
        return PitEvents(df, self.resolver)

    # -- calendar -------------------------------------------------------------------------------
    @property
    def calendar(self) -> list[date]:
        if self._calendar is None:
            first = self.start.date() - timedelta(days=self.params.prices.history_cal_days + 200)
            last = self.end.date() + timedelta(days=200)
            known = self.store.trading_days(first, last)
            # Store.trading_days ends with fetchone(), which on duckdb 2.x leaves a pending
            # result that makes the next register()-based write fail; drain it.
            self.store.con.execute("SELECT 1").fetchall()
            self._calendar = fill_calendar_gaps(known)
        return self._calendar

    def shift_trading_day(self, d: date, n: int) -> date:
        """The trading day n sessions after d (n<0: before). d itself need not trade: for n>0
        counting starts at the first session after d, for n<0 at the last session before d."""
        cal = self.calendar
        if n > 0:
            i = bisect.bisect_right(cal, d) + n - 1
        elif n < 0:
            i = bisect.bisect_left(cal, d) + n
        else:
            i = bisect.bisect_left(cal, d)
            if i < len(cal) and cal[i] == d:
                return d
            raise ValueError(f"{d} is not a trading day")
        if i < 0 or i >= len(cal):
            raise ValueError(f"trading day {n:+d} from {d} is outside the calendar")
        return cal[i]

    def is_trading_day(self, d: date) -> bool:
        cal = self.calendar
        i = bisect.bisect_left(cal, d)
        return i < len(cal) and cal[i] == d

    def sessions_until(self, d: date, n: int) -> list[date]:
        """The n trading days ending at d (d included if it trades)."""
        cal = self.calendar
        i = bisect.bisect_right(cal, d)
        return cal[max(0, i - n):i]

    # -- prices ---------------------------------------------------------------------------------
    def _load_bars(self, key: str) -> pd.DataFrame:
        pp = self.params.prices
        first = self.start.date() - timedelta(days=pp.history_cal_days)
        last = self.end.date()
        isin = SecurityResolver.isin(key)
        symbol = self.resolver.symbol(key)
        bars = pd.DataFrame()
        for exchange in pp.exchanges:
            series = list(pp.nse_equity_series) if exchange == "NSE" else None
            if isin:
                bars = self.store.prices(first, last, isins=[isin], exchange=exchange,
                                         series=series, adjusted=True)
            if bars.empty and symbol and exchange == "NSE":
                bars = self.store.prices(first, last, symbols=[symbol], exchange=exchange,
                                         series=series, adjusted=True)
            if not bars.empty:
                break
        if bars.empty:
            return bars
        bars = bars.copy()
        bars["trade_date"] = [as_date(d) for d in bars["trade_date"]]
        bars["volume"] = bars["volume"].fillna(0).astype(float)
        # One row per day: the most traded series (EQ normally; BE when in trade-to-trade).
        bars = (bars.sort_values(["trade_date", "volume"], ascending=[True, False])
                .drop_duplicates("trade_date", keep="first").reset_index(drop=True))
        bars["raw_close"] = bars["close"] / bars["adj_factor"].fillna(1.0)
        bars["traded_value"] = bars["close"] * bars["volume"]
        return bars

    def bars(self, key: str, as_of: datetime) -> pd.DataFrame:
        """Adjusted daily bars for the stock that were public at `as_of`, oldest first."""
        if key not in self._bars:
            self._bars[key] = self._load_bars(key)
        bars = self._bars[key]
        if bars.empty:
            return bars
        t = to_ist(as_of)
        last_day = t.date() if t.hour >= self.params.prices.bar_public_hour else (
            t.date() - timedelta(days=1))
        return bars[bars["trade_date"] <= last_day]


    # -- market cap -----------------------------------------------------------------------------
    def _load_mcap(self) -> dict[str, tuple[list[date], list[float | None], list[float | None]]]:
        try:
            rows = self.store.con.execute(
                "SELECT isin, trade_date, shares, market_cap_cr FROM mkt_market_cap "
                "WHERE isin IS NOT NULL ORDER BY isin, trade_date").fetchall()
        except Exception:  # noqa: BLE001 - a store without the market workstream's table
            rows = []
        out: dict[str, tuple[list[date], list[float | None], list[float | None]]] = {}
        for isin, d, shares, cap in rows:
            days, sh, caps = out.setdefault(isin, ([], [], []))
            days.append(as_date(d))
            sh.append(float(shares) if shares else None)
            caps.append(float(cap) if cap else None)
        return out

    def market_cap_cr(self, key: str, as_of: datetime,
                      raw_close: float | None = None) -> float | None:
        """Market cap in crore from `mkt_market_cap`: shares from the latest sample public at
        `as_of` times `raw_close` (the last unadjusted close), else that sample's own market
        cap. None when the stock has no sample yet."""
        isin = SecurityResolver.isin(key)
        if not isin:
            return None
        if self._mcap is None:
            self._mcap = self._load_mcap()
        found = self._mcap.get(isin)
        if not found:
            return None
        days, shares, caps = found
        t = to_ist(as_of)
        last_day = t.date() if t.hour >= self.params.prices.bar_public_hour else (
            t.date() - timedelta(days=1))
        i = bisect.bisect_right(days, last_day) - 1
        if i < 0:
            return None
        if shares[i] and raw_close and raw_close > 0:
            return shares[i] * raw_close / 1e7
        return caps[i]


# -- outputs -------------------------------------------------------------------------------------
def close_of(d: date) -> datetime:
    return at_ist(d, MARKET_CLOSE)


def make_output(*, code: str, kind: SignalKind | str, as_of: datetime, reason: str,
                key: str, ctx: RunContext, used: pd.DataFrame | pd.Series | list | None = None,
                strength: float = 1.0, hold_days: int | None = None,
                expires_at: datetime | None = None, symbol: str | None = None) -> SignalOutput:
    """Build a SignalOutput and enforce the point-in-time contract for the events it cites.

    `used` is the event rows (or one row) the decision relied on; each needs `fpa` and
    `event_id`, and may carry `event_ids` (copies merged by `dedupe`)."""
    event_ids: list[str] = []
    if used is not None and len(used):
        if isinstance(used, pd.Series):
            fpas, ids, merged = [used["fpa"]], [used["event_id"]], [used.get("event_ids")]
        elif isinstance(used, pd.DataFrame):
            fpas, ids = list(used["fpa"]), list(used["event_id"])
            merged = list(used["event_ids"]) if "event_ids" in used.columns else [None] * len(ids)
        else:  # a list of records (namedtuples) with fpa, event_id and optionally event_ids
            fpas, ids = [r.fpa for r in used], [r.event_id for r in used]
            merged = [getattr(r, "event_ids", None) for r in used]
        latest = max(fpas)
        if as_of < latest:
            raise PitViolation(f"{code} as_of {as_of} is before an event public at {latest}")
        for eid, more in zip(ids, merged, strict=True):
            event_ids.extend(more if isinstance(more, list) else [eid])
    event_ids = list(dict.fromkeys(event_ids))
    return SignalOutput(
        signal_code=code,
        kind=SignalKind(kind),
        as_of=to_ist(as_of),
        reason=reason,
        isin=SecurityResolver.isin(key),
        symbol=symbol or ctx.resolver.symbol(key),
        strength=round(max(0.0, min(1.0, strength)), 4),
        hold_days=hold_days,
        expires_at=to_ist(expires_at) if expires_at is not None else None,
        event_ids=event_ids,
    )


def sort_outputs(outputs: Iterable[SignalOutput]) -> list[SignalOutput]:
    return sorted(outputs, key=lambda o: (o.as_of, o.signal_code, o.kind.value, o.isin or "",
                                          o.symbol or "", o.reason))


def in_run(ctx: RunContext, outputs: Iterable[SignalOutput]) -> list[SignalOutput]:
    """Keep outputs whose as_of falls inside the run."""
    return [o for o in outputs if ctx.start <= o.as_of <= ctx.end]


class Signal(Protocol):
    code: str
    name: str

    def run(self, ctx: RunContext) -> list[SignalOutput]: ...

