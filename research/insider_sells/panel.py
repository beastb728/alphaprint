"""Wide daily price panel for the sell study: chained open prices, the characteristic cell of
every stock on every day, and helpers for returns over any open-to-open window.

Prices are chained from close/prev_close (NSE adjusts prev_close on ex-dates), as in
research/insider_buys/control.py. Features for day t are known at the close of t-1:

- cap_b: market-cap band (5 bands) from mkt_market_cap, a sample counting from the next day
- mom_b: prior-63-session return band (5 bands)
- med_val: median daily traded value over the prior 60 sessions (rupees)

Peers of a stock entered at the open of day i0 are every NSE stock in the same cap_b x mom_b
cell on i0. Each day's forward returns are trimmed at 1%/99% across all stocks first, so a few
broken series do not drive a cell mean.

The panel is cached as an .npz (float32) next to the path given, to keep reruns quick.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd

CAP_BINS = [0, 500, 2000, 10000, 50000, np.inf]
CAP_LABELS = ["<500Cr", "500-2kCr", "2k-10kCr", "10k-50kCr", ">50kCr"]
MOM_BINS = [-np.inf, -0.3, -0.1, 0.1, 0.3, np.inf]


@dataclass
class Panel:
    days: pd.DatetimeIndex
    isins: np.ndarray
    O: np.ndarray  # adj open, days x stocks, NaN when no bar
    C: np.ndarray  # adj close
    mcap: np.ndarray  # crore, known at prev close
    ret63: np.ndarray  # prior 63-session return, known at prev close
    med_val: np.ndarray  # median traded value, prior 60 sessions, known at prev close
    cap_b: np.ndarray  # int8, -1 unknown
    mom_b: np.ndarray

    def __post_init__(self):
        self.col = {k: j for j, k in enumerate(self.isins)}
        self.day_ix = {d: i for i, d in enumerate(self.days)}
        self._cache: dict[tuple[int, int], np.ndarray] = {}

    def next_day_ix(self, ts: pd.Timestamp) -> int | None:
        """Index of the fill day for information public at ts (IST): before 09:15 on a trading
        day that day, else the next trading day (as Calendar.fill_date)."""
        d = pd.Timestamp(ts.date())
        i = int(self.days.searchsorted(d))
        if i < len(self.days) and self.days[i] == d and (ts.hour, ts.minute) < (9, 15):
            return i
        i = int(self.days.searchsorted(d, side="right"))
        return i if i < len(self.days) else None

    def stock_ret(self, j: int, i0: int, i1: int) -> float:
        """Open(i0) -> open(i1); with no bar on i1, the last close before it (stale exit)."""
        a = self.O[i0, j]
        b = self.O[i1, j]
        if np.isnan(b):
            prior = self.C[i0:i1, j]
            prior = prior[~np.isnan(prior)]
            b = prior[-1] if len(prior) else np.nan
        return float(b / a - 1) if a > 0 else np.nan

    def _fwd(self, i0: int, i1: int) -> np.ndarray:
        key = (i0, i1)
        if key in self._cache:
            return self._cache[key]
        if len(self._cache) > 512:
            self._cache.clear()
        r = self.O[i1] / self.O[i0] - 1
        ok = np.isfinite(r)
        if ok.sum() > 20:
            lo, hi = np.nanquantile(r[ok], [0.01, 0.99])
            r = np.clip(r, lo, hi)
        self._cache[key] = r
        return r

    def ew_ret(self, i0: int, i1: int) -> float:
        return float(np.nanmean(self._fwd(i0, i1)))

    def peer_ret(self, i0: int, i1: int, cb: int, mb: int) -> float:
        if cb < 0 or mb < 0:
            return np.nan
        r = self._fwd(i0, i1)
        m = (self.cap_b[i0] == cb) & (self.mom_b[i0] == mb) & np.isfinite(r)
        return float(r[m].mean()) if m.sum() >= 5 else np.nan


def _wide(px: pd.DataFrame, col: str, days, isins) -> np.ndarray:
    w = px.pivot(index="trade_date", columns="isin", values=col)
    return w.reindex(index=days, columns=isins).to_numpy(dtype=np.float32)


def load_panel(store_path: str, cache: str) -> Panel:
    if os.path.exists(cache):
        z = np.load(cache, allow_pickle=True)
        return Panel(days=pd.DatetimeIndex(z["days"]), isins=z["isins"], O=z["O"], C=z["C"],
                     mcap=z["mcap"], ret63=z["ret63"], med_val=z["med_val"],
                     cap_b=z["cap_b"], mom_b=z["mom_b"])
    con = duckdb.connect(store_path, read_only=True)
    con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
    px = con.execute("""
        SELECT isin, trade_date, open, close, prev_close, turnover FROM prices_daily
        WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ','SM','ST') AND isin IS NOT NULL
          AND close > 0 AND prev_close > 0 AND open > 0
        QUALIFY row_number() OVER (PARTITION BY isin, trade_date ORDER BY series) = 1
        ORDER BY isin, trade_date
    """).df()
    cap = con.execute("""SELECT isin, trade_date AS cap_day, market_cap_cr FROM mkt_market_cap
                         WHERE isin IS NOT NULL AND market_cap_cr > 0""").df()
    con.close()
    px["d"] = (px["close"] / px["prev_close"]).clip(0.2, 5.0)
    px["adj_close"] = px.groupby("isin", sort=False)["d"].cumprod()
    px["adj_open"] = px["open"] / px["close"] * px["adj_close"]
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    days = pd.DatetimeIndex(sorted(px["trade_date"].unique()))
    isins = np.array(sorted(px["isin"].unique()))
    O = _wide(px, "adj_open", days, isins)
    C = _wide(px, "adj_close", days, isins)
    T = _wide(px, "turnover", days, isins)
    del px

    Cf = pd.DataFrame(C).ffill()
    ret63 = (Cf / Cf.shift(63) - 1).shift(1).to_numpy(dtype=np.float32)
    med = pd.DataFrame(T).rolling(60, min_periods=40).median().shift(1)
    med_val = med.to_numpy(dtype=np.float32)
    del Cf, med, T

    cap["cap_day"] = pd.to_datetime(cap["cap_day"]) + pd.Timedelta(days=1)  # known next day
    cap = cap.sort_values("cap_day").drop_duplicates(["isin", "cap_day"], keep="last")
    cw = cap.pivot(index="cap_day", columns="isin", values="market_cap_cr")
    cw = cw.reindex(columns=isins)
    cw = cw.reindex(cw.index.union(days)).ffill().reindex(days)
    mcap = cw.to_numpy(dtype=np.float32)

    def band(x, bins):
        b = np.digitize(x, bins[1:-1]).astype(np.int8)
        b[~np.isfinite(x)] = -1
        return b

    cap_b = band(mcap, CAP_BINS)
    mom_b = band(ret63, MOM_BINS)
    np.savez(cache, days=days.to_numpy(), isins=isins, O=O, C=C, mcap=mcap, ret63=ret63,
             med_val=med_val, cap_b=cap_b, mom_b=mom_b)
    return Panel(days=days, isins=isins, O=O, C=C, mcap=mcap, ret63=ret63, med_val=med_val,
                 cap_b=cap_b, mom_b=mom_b)
