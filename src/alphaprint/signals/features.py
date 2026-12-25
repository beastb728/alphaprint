"""Price and filing features shared by the signals. Every function takes data that is already
point-in-time (bars from `RunContext.bars`, events from `PitEvents.visible`)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

from alphaprint.core.timeutil import to_ist
from alphaprint.signals.base import PitEvents, RunContext, num, py_ts
from alphaprint.signals.params import LiquidityParams


def trailing_return(bars: pd.DataFrame, sessions: int) -> float | None:
    """Close-to-close return over the last `sessions` bars; None if history is short."""
    if len(bars) <= sessions:
        return None
    closes = bars["close"].to_numpy()
    start, end = closes[-1 - sessions], closes[-1]
    if not start or start <= 0:
        return None
    return float(end / start - 1.0)


def daily_vol(bars: pd.DataFrame, sessions: int) -> float | None:
    """Standard deviation of daily close-to-close returns over the last `sessions` returns."""
    if len(bars) <= sessions:
        return None
    closes = bars["close"].to_numpy()[-1 - sessions:]
    rets = closes[1:] / closes[:-1] - 1.0
    return float(np.std(rets, ddof=1))


def high_ratio(bars: pd.DataFrame, sessions: int = 250) -> float | None:
    """Last close over the highest close of the last `sessions` bars (1.0 = at the high)."""
    if bars.empty:
        return None
    window = bars["close"].to_numpy()[-sessions:]
    peak = float(np.max(window))
    return float(window[-1] / peak) if peak > 0 else None


@dataclass(frozen=True)
class Liquidity:
    ok: bool
    median_value_inr: float | None
    traded_fraction: float
    last_raw_close: float | None
    reason: str


def liquidity(ctx: RunContext, bars: pd.DataFrame, lp: LiquidityParams,
              as_of: datetime) -> Liquidity:
    """Median daily traded value, share of sessions traded and last unadjusted close, over the
    `adv_window` exchange sessions whose bars were public at `as_of` (a suspended or stale stock
    shows up as untraded sessions)."""
    if bars.empty:
        return Liquidity(False, None, 0.0, None, "no price history")
    t = to_ist(as_of)
    known_through = t.date() if t.hour >= ctx.params.prices.bar_public_hour else (
        t.date() - timedelta(days=1))
    sessions = ctx.sessions_until(known_through, lp.adv_window)
    window = bars[bars["trade_date"].isin(set(sessions))]
    traded = window[window["volume"] > 0]
    frac = len(traded) / max(1, len(sessions))
    # Days without a trade count as zero value.
    values = list(traded["traded_value"]) + [0.0] * (len(sessions) - len(traded))
    median = float(np.median(values)) if values else None
    raw_close = float(bars["raw_close"].iloc[-1])
    if len(sessions) < lp.adv_window or median is None:
        return Liquidity(False, median, frac, raw_close, "short price history")
    if frac < lp.min_traded_fraction:
        return Liquidity(False, median, frac, raw_close, f"traded on {frac:.0%} of sessions")
    if median < lp.min_adv_inr:
        return Liquidity(False, median, frac, raw_close, f"median value Rs{median:,.0f}")
    if raw_close < lp.min_price_inr:
        return Liquidity(False, median, frac, raw_close, f"price Rs{raw_close:.2f}")
    return Liquidity(True, median, frac, raw_close, "ok")


def estimate_shares_outstanding(events: pd.DataFrame) -> float | None:
    """Shares outstanding from public filings, newest evidence first.

    Uses an explicit `shares_outstanding` / `total_shares` payload key when a collector adds one;
    otherwise infers it from insider trades: quantity / (post_pct - pre_pct) when the holding
    moved by at least 0.05 percentage points (so rounding of the percentages stays under ~10%).
    Returns the median of the last ten estimates.
    """
    if events.empty:
        return None
    estimates: list[float] = []
    for p in reversed(list(events["payload"])):
        p = p or {}
        explicit = num(p.get("shares_outstanding")) or num(p.get("total_shares"))
        if explicit and explicit > 0:
            estimates.append(explicit)
        else:
            qty, pre, post = num(p.get("quantity")), num(p.get("pre_pct")), num(p.get("post_pct"))
            if qty and pre is not None and post is not None and abs(post - pre) >= 0.05:
                estimates.append(qty / (abs(post - pre) / 100.0))
        if len(estimates) >= 10:
            break
    return float(np.median(estimates)) if estimates else None


def market_cap_cr(events: pd.DataFrame, raw_close: float | None) -> float | None:
    """Market cap in crore: an explicit `market_cap_cr` payload value wins, else shares x price."""
    if not events.empty:
        for p in reversed(list(events["payload"])):
            explicit = num((p or {}).get("market_cap_cr"))
            if explicit and explicit > 0:
                return explicit
    shares = estimate_shares_outstanding(events)
    if shares is None or raw_close is None:
        return None
    return shares * raw_close / 1e7


def pledge_creations(pledges: PitEvents, insiders: PitEvents | None, key: str,
                     as_of: datetime, lookback_cal_days: int,
                     insider_txns: tuple[str, ...] = ("pledge", "pledge_invoke")) -> pd.DataFrame:
    """Pledge creations/invocations for the stock public within the lookback before as_of."""
    since = as_of - timedelta(days=lookback_cal_days)
    frames = []
    pl = pledges.visible(as_of, key=key, since=since)
    if not pl.empty:
        acts = pl["payload"].map(lambda p: str((p or {}).get("action", "")).lower())
        frames.append(pl[acts.isin({"creation", "invocation"})])
    if insiders is not None:
        it = insiders.visible(as_of, key=key, since=since)
        if not it.empty:
            txn = it["payload"].map(lambda p: str((p or {}).get("txn_type", "")).lower())
            frames.append(it[txn.isin(set(insider_txns))])
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pledges.df.iloc[0:0]
    return pd.concat(frames).sort_values("fpa", kind="mergesort")


def latest_fpa(df: pd.DataFrame) -> datetime:
    return py_ts(max(df["fpa"]))
