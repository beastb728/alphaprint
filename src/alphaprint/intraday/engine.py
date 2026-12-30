"""Bar-by-bar replay of intraday rules (RULES.md sections 0.1-0.3).

Two passes:

1. Path pass. For each symbol and session day, each rule looks at the day's bars and returns
   `Setup`s: a decision made at the close of bar `decide_idx`. `simulate` turns a setup into a
   `Candidate`: filled at the next bar's open plus slippage, then walked forward bar by bar to its
   stop, target or time exit. If one bar touches both stop and target, the stop wins. A
   candidate's prices do not depend on its size, so this pass needs no account state.

2. Account pass. Day by day, candidates are taken in entry-time order and sized from the
   equity at the start of the day: risk 0.5% of equity, at most Rs 25,000 (or a quarter of
   equity, if lower) per position. A candidate is skipped if 4 positions are already open, the
   day's closed P&L has reached -Rs 1,500, or the same rule already holds that symbol. Fees are
   charged per trade.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date

import numpy as np
import pandas as pd

from alphaprint.intraday import config
from alphaprint.intraday.config import Session
from alphaprint.intraday.costs import CRYPTO_TAX, Slippage


@dataclass
class DayBars:
    """One symbol's bars for one session day. `mod` is each bar's start, in minutes after
    midnight in the session's time zone; a bar covers [mod, mod + bar_min)."""

    symbol: str
    day: date
    session: Session
    bar_min: int
    ts: np.ndarray  # bar start, naive datetime64[ns] in UTC
    mod: np.ndarray
    open: np.ndarray
    high: np.ndarray
    low: np.ndarray
    close: np.ndarray
    volume: np.ndarray
    prev_close: float | None = None  # India: the official NSE close of the previous session
    skip_reasons: frozenset[str] = frozenset()
    extra: dict[str, np.ndarray] = field(default_factory=dict)  # per-bar extra columns
    info: dict = field(default_factory=dict)  # per-day facts (e.g. funding signal)

    def __len__(self) -> int:
        return len(self.mod)

    def end_idx(self, minute: int) -> int | None:
        """Index of the bar that ends exactly at `minute` (decision time), if present."""
        hit = np.nonzero(self.mod + self.bar_min == minute)[0]
        return int(hit[0]) if len(hit) else None

    def first_at_or_after(self, minute: int) -> int | None:
        hit = np.nonzero(self.mod >= minute)[0]
        return int(hit[0]) if len(hit) else None


@dataclass(frozen=True)
class Setup:
    rule: str
    side: int  # +1 long, -1 short
    decide_idx: int  # decision at this bar's close; entry at the next bar's open
    stop: float
    target: float | None = None  # absolute price
    target_r: float | None = None  # or a multiple of the risk taken at the actual fill
    exit_min: int | None = None  # time exit (minute of day); default the session's flat time
    max_hold_min: int | None = None


@dataclass(frozen=True)
class Candidate:
    rule: str
    symbol: str
    market: str
    day: date
    side: int
    entry_ts: pd.Timestamp
    exit_ts: pd.Timestamp  # when the position is gone (end of the exit bar for intrabar exits)
    entry_price: float  # including slippage
    exit_price: float  # including slippage
    risk_per_unit: float
    reason: str  # stop | target | time | max_hold | end
    crosses_funding: bool = False
    funding_rate: float | None = None  # the 16:00 UTC rate, when known (longs pay it)


@dataclass
class Trade:
    cand: Candidate
    qty: float
    fees: float
    pnl: float
    pnl_after_tax: float


@dataclass
class Result:
    trades: list[Trade] = field(default_factory=list)
    equity: pd.Series | None = None  # equity after each session day
    skipped: dict[str, int] = field(default_factory=dict)

    def frame(self) -> pd.DataFrame:
        rows = [{"rule": t.cand.rule, "market": t.cand.market, "symbol": t.cand.symbol,
                 "day": t.cand.day, "side": t.cand.side, "entry_ts": t.cand.entry_ts,
                 "exit_ts": t.cand.exit_ts, "entry_price": t.cand.entry_price,
                 "exit_price": t.cand.exit_price, "qty": t.qty, "fees": t.fees, "pnl": t.pnl,
                 "pnl_after_tax": t.pnl_after_tax, "reason": t.cand.reason}
                for t in self.trades]
        return pd.DataFrame(rows, columns=["rule", "market", "symbol", "day", "side",
                                           "entry_ts", "exit_ts", "entry_price", "exit_price",
                                           "qty", "fees", "pnl", "pnl_after_tax", "reason"])


# ------------------------------------------------------------------------------------------
# Splitting bars into session days
# ------------------------------------------------------------------------------------------
def iter_days(bars: pd.DataFrame, symbol: str, session: Session, bar_min: int,
              prev_close: dict[date, float] | None = None,
              skip: dict[date, frozenset[str]] | None = None,
              min_bars: int = 10, extra_cols: tuple[str, ...] = (),
              info: dict[date, dict] | None = None) -> Iterator[DayBars]:
    """Yield the session days of one symbol's bars (ts ascending, UTC). Days with fewer than
    `min_bars` bars inside the window are dropped (holidays, data gaps)."""
    if bars.empty:
        return
    local = bars["ts"].dt.tz_convert(session.tz)
    mod = (local.dt.hour * 60 + local.dt.minute).to_numpy()
    inside = (mod >= session.open_min) & (mod < session.close_min)
    df = bars.loc[inside].copy()
    df["mod"] = mod[inside]
    df["day"] = local[inside].dt.date
    for day, g in df.groupby("day", sort=True):
        if len(g) < min_bars:
            continue
        yield DayBars(
            symbol=symbol, day=day, session=session, bar_min=bar_min,
            ts=g["ts"].dt.tz_convert("UTC").dt.tz_localize(None).to_numpy(),
            mod=g["mod"].to_numpy(),
            open=g["open"].to_numpy(float), high=g["high"].to_numpy(float),
            low=g["low"].to_numpy(float), close=g["close"].to_numpy(float),
            volume=g["volume"].to_numpy(float),
            prev_close=prev_close.get(day) if prev_close is not None else None,
            skip_reasons=skip.get(day, frozenset()) if skip is not None else frozenset(),
            extra={c: g[c].to_numpy(float) for c in extra_cols},
            info=(info or {}).get(day, {}))


# ------------------------------------------------------------------------------------------
# Path pass
# ------------------------------------------------------------------------------------------
FUNDING_MIN = 16 * 60  # Binance perpetual funding settles at 16:00 UTC inside the window


def simulate(day: DayBars, s: Setup, slip: Slippage) -> Candidate | None:
    """Fill a setup at the next bar's open and walk it to its exit. None if there is no next
    bar, the entry is past the exit time, or the price already gapped through the stop."""
    i = s.decide_idx + 1
    if i >= len(day):
        return None
    exit_min = s.exit_min if s.exit_min is not None else day.session.flat_min
    if day.mod[i] >= exit_min:
        return None
    side = s.side
    entry = day.open[i] * (1 + side * slip.frac("entry"))
    risk = (entry - s.stop) * side
    if risk <= 0:
        return None  # a real trader would cancel: the stop is already through
    target = s.target
    if s.target_r is not None:
        target = entry + side * s.target_r * risk
    if target is not None and (target - entry) * side <= 0:
        return None
    hold_until = day.mod[i] + s.max_hold_min if s.max_hold_min else None
    bar_ns = np.timedelta64(day.bar_min, "m")
    reason, px, out_ts = "end", None, None
    for j in range(i, len(day)):
        if day.mod[j] >= exit_min or (hold_until is not None and day.mod[j] >= hold_until):
            reason = "time" if day.mod[j] >= exit_min else "max_hold"
            px = day.open[j] * (1 - side * slip.frac("exit"))
            out_ts = day.ts[j]
            break
        o, h, lo = day.open[j], day.high[j], day.low[j]
        stop_hit = lo <= s.stop if side > 0 else h >= s.stop
        if stop_hit:
            raw = min(o, s.stop) if side > 0 else max(o, s.stop)
            if j == i:
                raw = s.stop  # the entry bar opened on the right side of the stop
            px = raw * (1 - side * slip.frac("stop"))
            reason, out_ts = "stop", day.ts[j] + bar_ns
            break
        if target is not None and (h >= target if side > 0 else lo <= target):
            raw = max(o, target) if side > 0 else min(o, target)
            if j == i:
                raw = target
            px = raw * (1 - side * slip.frac("exit"))
            reason, out_ts = "target", day.ts[j] + bar_ns
            break
    if px is None:
        px = day.close[-1] * (1 - side * slip.frac("exit"))
        out_ts = day.ts[-1] + bar_ns
    entry_mod, exit_mod = day.mod[i], (pd.Timestamp(out_ts, tz="UTC").tz_convert(day.session.tz))
    exit_mod = exit_mod.hour * 60 + exit_mod.minute
    crosses = (day.session.market == "crypto" and entry_mod < FUNDING_MIN <= exit_mod)
    return Candidate(rule=s.rule, symbol=day.symbol, market=day.session.market, day=day.day,
                     side=side, entry_ts=pd.Timestamp(day.ts[i], tz="UTC"),
                     exit_ts=pd.Timestamp(out_ts, tz="UTC"), entry_price=float(entry),
                     exit_price=float(px), risk_per_unit=float(risk), reason=reason,
                     crosses_funding=crosses,
                     funding_rate=day.info.get("fund_1600_rate") if crosses else None)


# ------------------------------------------------------------------------------------------
# Account pass
# ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Account:
    start_cash: float = config.START_CASH
    risk_pct: float = config.RISK_PCT
    max_position: float = config.MAX_POSITION
    max_open: int = config.MAX_OPEN
    daily_loss_limit: float = config.DAILY_LOSS_LIMIT
    min_risk_pct: float = config.MIN_RISK_PCT


def size(c: Candidate, equity: float, acct: Account) -> float:
    risk = max(c.risk_per_unit, c.entry_price * acct.min_risk_pct)
    cap_value = min(acct.max_position, equity / acct.max_open)
    return max(0.0, min(equity * acct.risk_pct / risk, cap_value / c.entry_price))


def run_account(cands: Iterable[Candidate], costs_for: Callable[[str], object],
                acct: Account | None = None, priority: dict[str, int] | None = None,
                tax: bool = False, per_day_cap: dict[str, int] | None = None) -> Result:
    """Take candidates through the account. `costs_for(market)` returns the fee model.
    `priority` orders rules entering on the same bar (lower first); `per_day_cap` limits
    entries per rule, symbol and day (default 1)."""
    acct = acct or Account()
    pri = priority or {}
    by_day: dict[date, list[Candidate]] = {}
    for c in cands:
        by_day.setdefault(c.day, []).append(c)
    res = Result()
    caps = per_day_cap or {}
    skipped = {"max_open": 0, "loss_limit": 0, "same_symbol": 0, "day_cap": 0, "too_small": 0}
    equity = acct.start_cash
    curve: dict[date, float] = {}
    for day in sorted(by_day):
        todays = sorted(by_day[day], key=lambda c: (c.entry_ts, pri.get(c.rule, 99), c.symbol))
        start_equity = equity
        taken: list[Trade] = []
        for c in todays:
            open_now = [t for t in taken if t.cand.entry_ts <= c.entry_ts < t.cand.exit_ts]
            closed_pnl = sum(t.pnl for t in taken if t.cand.exit_ts <= c.entry_ts)
            if closed_pnl <= -acct.daily_loss_limit:
                skipped["loss_limit"] += 1
                continue
            if len(open_now) >= acct.max_open:
                skipped["max_open"] += 1
                continue
            if any(t.cand.rule == c.rule and t.cand.symbol == c.symbol for t in open_now):
                skipped["same_symbol"] += 1
                continue
            done = sum(t.cand.rule == c.rule and t.cand.symbol == c.symbol for t in taken)
            if done >= caps.get(c.rule, 1):
                skipped["day_cap"] += 1
                continue
            qty = size(c, start_equity, acct)
            if c.market == "india":
                qty = float(np.floor(qty))  # whole shares
            if qty <= 0:
                skipped["too_small"] += 1
                continue
            ev, xv = qty * c.entry_price, qty * c.exit_price
            if c.funding_rate is not None:  # the actual rate: longs pay it, shorts receive it
                fees = costs_for(c.market).round_trip(c.side, ev, xv, False)
                funding = -c.side * c.funding_rate * ev
            else:  # unknown rate: a flat 0.01% charge (RULES.md 0.4)
                fees = costs_for(c.market).round_trip(c.side, ev, xv, c.crosses_funding)
                funding = 0.0
            pnl = c.side * (xv - ev) - fees + funding
            after = pnl - CRYPTO_TAX * max(pnl, 0.0) if (tax and c.market == "crypto") else pnl
            taken.append(Trade(c, qty, fees, pnl, after))
        equity += sum(t.pnl for t in taken)
        curve[day] = equity
        res.trades.extend(taken)
    res.equity = pd.Series(curve, dtype=float)
    res.skipped = skipped
    return res
