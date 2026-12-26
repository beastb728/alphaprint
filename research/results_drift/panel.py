"""Wide NSE price panel (trading days x ISINs, float32) shared by build.py and s1_overlay.py.

Prices are chained from close/prev_close as in research/outside_stakes/control.py, so splits
and bonuses do not show up as returns. Peer cells are market-cap band x prior-63-session-return
band, both as known at close(t-1): row t of `cell` describes the stock before day t.
"""

from dataclasses import dataclass

import duckdb
import numpy as np
import pandas as pd

from alphaprint.backtest.costs import IndianDeliveryCosts, LiquiditySlippage

CAP_BINS = [0, 500, 2000, 10000, 50000, np.inf]
MOM_BINS = [-np.inf, -0.3, -0.1, 0.1, 0.3, np.inf]
TRADE_VALUE = 100_000.0


@dataclass
class Panel:
    cal: pd.DatetimeIndex
    isins: pd.Index
    C: np.ndarray  # adjusted close
    O: np.ndarray  # adjusted open
    V: np.ndarray  # traded value, rupees
    Cf: np.ndarray  # last close, carried up to 10 sessions
    cap_prev: np.ndarray  # market cap (Cr) known at close(t-1)
    mom_prev: np.ndarray  # 63-session return to close(t-1)
    cell: np.ndarray  # peer cell id 0..24, -1 if unknown

    @property
    def T(self):
        return len(self.cal)

    @property
    def N(self):
        return len(self.isins)


def _lag1(a):
    return np.vstack([np.full((1, a.shape[1]), np.nan, a.dtype), a[:-1]])


def shift_up(a, k):
    """Row t holds a[t+k] (NaN past the end)."""
    out = np.full_like(a, np.nan)
    if k < len(a):
        out[: len(a) - k] = a[k:]
    return out


def load(con: duckdb.DuckDBPyConnection) -> Panel:
    px = con.execute("""
        SELECT isin, trade_date, open, close, prev_close, volume FROM prices_daily
        WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ','SM','ST') AND isin IS NOT NULL
          AND close > 0 AND prev_close > 0 AND open > 0
        QUALIFY row_number() OVER (PARTITION BY isin, trade_date
                                   ORDER BY volume DESC NULLS LAST, series) = 1
        ORDER BY isin, trade_date
    """).df()
    cap = con.execute("""SELECT isin, trade_date AS cap_day, market_cap_cr FROM mkt_market_cap
                         WHERE isin IS NOT NULL AND market_cap_cr > 0""").df()
    px["d"] = (px["close"] / px["prev_close"]).clip(0.2, 5.0)
    px["adj_close"] = px.groupby("isin", sort=False)["d"].cumprod()
    px["adj_open"] = px["open"] / px["close"] * px["adj_close"]
    px["value"] = px["close"] * px["volume"]
    px["trade_date"] = pd.to_datetime(px["trade_date"])
    cal = pd.DatetimeIndex(sorted(px["trade_date"].unique()))
    isins = pd.Index(sorted(px["isin"].unique()))
    T, N = len(cal), len(isins)
    ri, ci = cal.get_indexer(px["trade_date"]), isins.get_indexer(px["isin"])

    def wide(col):
        a = np.full((T, N), np.nan, dtype=np.float32)
        a[ri, ci] = px[col].to_numpy(dtype=np.float32)
        return a

    C, O, V = wide("adj_close"), wide("adj_open"), wide("value")
    del px
    Cf = pd.DataFrame(C).ffill(limit=10).to_numpy(dtype=np.float32)
    mom = np.full_like(C, np.nan)
    mom[63:] = Cf[63:] / Cf[:-63] - 1
    # market cap known the day after its date, carried forward
    cap["cap_day"] = pd.to_datetime(cap["cap_day"]) + pd.Timedelta(days=1)
    cap = cap[cap["isin"].isin(isins)].drop_duplicates(["isin", "cap_day"], keep="last")
    capw = cap.pivot(index="cap_day", columns="isin", values="market_cap_cr")
    capw = capw.reindex(capw.index.union(cal)).sort_index().ffill().reindex(cal)
    CAP = capw.reindex(columns=isins).to_numpy(dtype=np.float32)
    cap_prev, mom_prev = _lag1(CAP), _lag1(mom)
    cap_b = np.digitize(cap_prev, CAP_BINS[1:-1]).astype(np.int8)
    mom_b = np.digitize(mom_prev, MOM_BINS[1:-1]).astype(np.int8)
    cell = (cap_b * 5 + mom_b).astype(np.int16)
    cell[np.isnan(cap_prev) | np.isnan(mom_prev)] = -1
    print("panel", T, "days x", N, "stocks", flush=True)
    return Panel(cal, isins, C, O, V, Cf, cap_prev, mom_prev, cell)


def _wins(row):
    ok = np.isfinite(row)
    if ok.sum() < 20:
        return row
    lo, hi = np.nanquantile(row, [0.01, 0.99])
    return np.clip(row, lo, hi)


def cell_and_market_means(p: Panel, a: np.ndarray):
    """Per row t: winsorised (1/99 that day) means of `a` over each peer cell (T x 25, cells
    with fewer than 5 stocks left NaN) and over all stocks (T)."""
    cm = np.full((p.T, 25), np.nan, np.float32)
    mm = np.full(p.T, np.nan, np.float32)
    for t in range(p.T):
        r = _wins(a[t])
        ok = np.isfinite(r)
        if ok.sum() < 20:
            continue
        mm[t] = r[ok].mean()
        k = ok & (p.cell[t] >= 0)
        s = np.bincount(p.cell[t][k], weights=r[k], minlength=25)
        n = np.bincount(p.cell[t][k], minlength=25)
        with np.errstate(invalid="ignore", divide="ignore"):
            cm[t] = np.where(n >= 5, s / n, np.nan)
    return cm, mm


def forward(p: Panel, lag: int, horizons):
    """For each row t: open(t+lag) -> open(t+lag+h) returns (exit at the last close when the
    stock has no bar), with peer-cell and all-stock means. Returns {h: (f, cell_mean, mkt)}."""
    Oexit = np.where(np.isnan(p.O), p.Cf, p.O)
    O_entry = shift_up(p.O, lag)
    out = {}
    for h in horizons:
        f = shift_up(Oexit, lag + h) / O_entry - 1
        cm, mm = cell_and_market_means(p, f)
        out[h] = (f, cm, mm)
    return out


def median_value(p: Panel, rows, cols, window=60):
    """Median daily traded value over the `window` sessions before each row (point in time)."""
    with np.errstate(all="ignore"):
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            return np.array([np.nanmedian(p.V[max(a - window, 0):a, b]) if a > 0 else np.nan
                             for a, b in zip(rows, cols)])


def round_trip_cost(med_values):
    """Delivery charges on a Rs 1 lakh round trip plus twice the liquidity slippage."""
    rt = IndianDeliveryCosts().round_trip_pct(TRADE_VALUE) / 100
    slip = LiquiditySlippage()
    return np.array([rt + 2 * slip.slippage_bps(m if np.isfinite(m) else None,
                                                TRADE_VALUE) / 1e4 for m in med_values])
