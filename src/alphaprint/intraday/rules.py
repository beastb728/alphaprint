"""The four standard intraday rules, exactly as approved in research/intraday/RULES.md.

Each rule is a class with `setups(day, state)`. `state` is a dict that persists across one
symbol's days (for rolling averages); rules only ever read days before the current one from it.
Names: I1 opening range breakout, I2 intraday momentum, I3 VWAP pullback, I4 gap fade.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from alphaprint.intraday import config
from alphaprint.intraday.engine import DayBars, Setup


def _hm(h: int, m: int) -> int:
    return h * 60 + m


def _is_large(day: DayBars) -> bool:
    """Index ETF and BTC/ETH get the tighter thresholds."""
    if day.session.market == "crypto":
        return day.symbol in config.CRYPTO_MAJORS
    return day.symbol == config.INDEX_ETF


# ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class OpeningRangeBreakout:
    """I1. Range = first 15 minutes. Width 0.25-2.0% of price; first-15-minute volume at least
    1.5x its average over the previous (up to) 20 days, with at least 5 days of history.
    The first bar closing above the high buys, below the low shorts; one entry a day. Stop at
    the other side (the midpoint if the range is wider than 1%). Target 2R, else flat."""

    name: str = "I1"
    range_min: int = 15
    min_width: float = 0.0025
    max_width: float = 0.02
    mid_stop_width: float = 0.01
    rel_vol: float = 1.5
    vol_days: int = 20
    min_vol_days: int = 5
    target_r: float = 2.0

    def entry_end(self, day: DayBars) -> int:
        return _hm(11, 30) if day.session.market == "india" else _hm(17, 0)

    def setups(self, day: DayBars, state: dict) -> list[Setup]:
        o = day.session.open_min
        rng = day.mod < o + self.range_min
        hist: list[float] = state.setdefault("first_vol", [])
        if rng.sum() * day.bar_min < self.range_min or day.mod[0] != o:
            return []  # the range is incomplete: no trade, no history entry
        hi, lo = float(day.high[rng].max()), float(day.low[rng].min())
        vol = float(day.volume[rng].sum())
        past = hist[-self.vol_days:]
        hist.append(vol)
        if len(past) < self.min_vol_days:
            return []
        avg = float(np.mean(past))
        if avg <= 0 or vol < self.rel_vol * avg:
            return []
        mid = (hi + lo) / 2
        width = (hi - lo) / mid
        if not (self.min_width <= width <= self.max_width):
            return []
        end = self.entry_end(day)
        for k in np.nonzero(~rng)[0]:
            if day.mod[k] + day.bar_min > end:
                break
            c = day.close[k]
            if c > hi or c < lo:
                side = 1 if c > hi else -1
                if width > self.mid_stop_width:
                    stop = mid
                else:
                    stop = lo if side > 0 else hi
                return [Setup(self.name, side, int(k), stop, target_r=self.target_r)]
        return []


# ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class IntradayMomentum:
    """I2. India: return from the previous official close to 9:45; enter at 14:45, exit 15:15.
    Crypto: return from 14:30 to 15:00 UTC; enter at 20:30, exit 21:00 UTC. Trade in the
    signal's direction if it is at least 0.25% (index ETF, BTC, ETH) or 0.5% (others). Stop
    0.3% / 0.6% from the price at the decision."""

    name: str = "I2"

    def setups(self, day: DayBars, state: dict) -> list[Setup]:
        large = _is_large(day)
        thr = 0.0025 if large else 0.005
        stop_pct = 0.003 if large else 0.006
        if day.session.market == "india":
            ref = day.prev_close
            sig_idx = day.end_idx(_hm(9, 45))
            dec_idx = day.end_idx(_hm(14, 45))
        else:
            ref = float(day.open[0]) if day.mod[0] == day.session.open_min else None
            sig_idx = day.end_idx(_hm(15, 0))
            dec_idx = day.end_idx(_hm(20, 30))
        if ref is None or ref <= 0 or sig_idx is None or dec_idx is None:
            return []
        r = day.close[sig_idx] / ref - 1
        if abs(r) < thr:
            return []
        side = 1 if r > 0 else -1
        stop = day.close[dec_idx] * (1 - side * stop_pct)
        return [Setup(self.name, side, dec_idx, stop)]


# ------------------------------------------------------------------------------------------
def vwap(day: DayBars) -> np.ndarray:
    """Running VWAP from the session open on typical price (h+l+c)/3. Bars before the first
    volume (Yahoo's opening bar can show zero) use the typical price itself."""
    tp = (day.high + day.low + day.close) / 3
    cv = np.cumsum(day.volume)
    cpv = np.cumsum(tp * day.volume)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.where(cv > 0, cpv / np.where(cv > 0, cv, 1), tp)
    return out


@dataclass(frozen=True)
class VwapPullback:
    """I3. Trend day: in the first hour at least 80% of bars closed on one side of VWAP and the
    price at the hour mark is at least 0.75% from the reference (India: previous close; crypto:
    window open). Then, until 14:00 IST / 19:30 UTC, a bar that touches VWAP and closes back on
    the trend side enters at the next open. Stop 0.05% beyond that bar's extreme, at least 0.2%
    from its close. Target 2R, else flat. At most 2 entries a day (enforced by the account)."""

    name: str = "I3"
    trend_min: int = 60
    frac: float = 0.8
    move: float = 0.0075
    stop_buffer: float = 0.0005
    min_risk: float = 0.002
    target_r: float = 2.0
    max_per_day: int = 2

    def entry_end(self, day: DayBars) -> int:
        return _hm(14, 0) if day.session.market == "india" else _hm(19, 30)

    def setups(self, day: DayBars, state: dict) -> list[Setup]:
        o = day.session.open_min
        if day.mod[0] != o:
            return []
        ref = day.prev_close if day.session.market == "india" else float(day.open[0])
        if ref is None or ref <= 0:
            return []
        v = vwap(day)
        first = day.mod < o + self.trend_min
        hour_idx = day.end_idx(o + self.trend_min)
        if hour_idx is None or first.sum() == 0:
            return []
        above = float(np.mean(day.close[first] > v[first]))
        below = float(np.mean(day.close[first] < v[first]))
        r = day.close[hour_idx] / ref - 1
        if above >= self.frac and r >= self.move:
            side = 1
        elif below >= self.frac and r <= -self.move:
            side = -1
        else:
            return []
        end = self.entry_end(day)
        out: list[Setup] = []
        for k in range(hour_idx + 1, len(day)):
            if day.mod[k] + day.bar_min > end:
                break
            c = day.close[k]
            if side > 0 and day.low[k] <= v[k] < c:
                stop = min(day.low[k] * (1 - self.stop_buffer), c * (1 - self.min_risk))
            elif side < 0 and day.high[k] >= v[k] > c:
                stop = max(day.high[k] * (1 + self.stop_buffer), c * (1 + self.min_risk))
            else:
                continue
            out.append(Setup(self.name, side, k, stop, target_r=self.target_r))
        return out


# ------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class GapFade:
    """I4 (India only). Gap between 1% and 3% from the previous official close. Skipped on days
    with an overnight filing, results or a corporate action. If at 9:30 the price is back
    through the open (the gap is failing), fade it at the next open. Stop 0.1% beyond the
    9:15-9:30 extreme; target halfway back to the previous close; else flat at 15:15."""

    name: str = "I4"
    min_gap: float = 0.01
    max_gap: float = 0.03
    check_min: int = 15
    stop_buffer: float = 0.001

    def setups(self, day: DayBars, state: dict) -> list[Setup]:
        if day.session.market != "india" or day.prev_close is None or day.skip_reasons:
            return []
        o = day.session.open_min
        if day.mod[0] != o:
            return []
        op, pc = float(day.open[0]), day.prev_close
        gap = op / pc - 1
        if not (self.min_gap <= abs(gap) <= self.max_gap):
            return []
        k = day.end_idx(o + self.check_min)
        if k is None:
            return []
        first = day.mod < o + self.check_min
        target = (op + pc) / 2
        c = day.close[k]
        if gap > 0 and c < op:
            stop = float(day.high[first].max()) * (1 + self.stop_buffer)
            return [Setup(self.name, -1, k, stop, target=target)]
        if gap < 0 and c > op:
            stop = float(day.low[first].min()) * (1 - self.stop_buffer)
            return [Setup(self.name, 1, k, stop, target=target)]
        return []


STANDARD = (OpeningRangeBreakout(), IntradayMomentum(), VwapPullback(), GapFade())
BY_NAME = {r.name: r for r in STANDARD}
LABELS = {"I1": "Opening range breakout", "I2": "Intraday momentum", "I3": "VWAP pullback",
          "I4": "Gap fade"}
