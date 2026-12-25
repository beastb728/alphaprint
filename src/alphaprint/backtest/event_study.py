"""Event study: abnormal returns after any set of events or signals, from the next open.

For an event public at `ts` in stock i:

- t0 = date of `Store.next_open(ts)`; entry at t0's open (split/bonus adjusted).
- For each horizon h (default 1, 5, 20, 60 trading days), exit at the open of trading day
  t0 + h. If the stock has no bar that day it is marked at its last close (stale) and the
  event is flagged; a horizon past the last loaded price is left out.
- Raw return R = exit / entry - 1. Benchmark return B over the same open-to-open window from
  the equal-weight universe (or the Nifty proxy). Abnormal return AR = R - B
  (market-adjusted model: no estimation window, robust over short horizons).
- Mean AR with standard errors clustered by t0 date (events on one day share market news),
  and, as a stricter check, clustered by t0 month. t-statistics use G - 1 degrees of freedom.
- `mean_ar_net` deducts a round trip of delivery charges plus twice the liquidity-bucket
  slippage at t0, so an effect can be judged after costs.

Events with no bar on t0 (suspended or not yet listed) cannot be entered and are dropped
with a reason, as the engine would skip them.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
from scipy import stats

from alphaprint.backtest.benchmark import build_benchmarks
from alphaprint.backtest.costs import IndianDeliveryCosts, LiquiditySlippage
from alphaprint.backtest.data import Calendar, PricePanel
from alphaprint.core.config import IST
from alphaprint.core.store import Store

DEFAULT_HORIZONS = (1, 5, 20, 60)


@dataclass
class EventStudyResult:
    events: pd.DataFrame  # one row per event with R, B, AR per horizon
    summary: pd.DataFrame  # one row per (group, horizon)
    dropped: pd.DataFrame  # events that could not be entered, with reasons
    horizons: tuple[int, ...]
    benchmark: str
    params: dict[str, Any] = field(default_factory=dict)


def clustered_mean(values: Sequence[float], clusters: Sequence[Any]) -> dict[str, float]:
    """Mean with a cluster-robust standard error (CR1: G/(G-1) small-sample factor).

    V = G/(G-1) * sum_g (sum_{i in g} e_i)^2 / N^2, with e_i = x_i - mean.
    """
    x = np.asarray(values, dtype=float)
    c = np.asarray(list(clusters))
    keep = np.isfinite(x)
    x, c = x[keep], c[keep]
    n = len(x)
    if n == 0:
        return {"n": 0, "clusters": 0, "mean": float("nan"), "se": float("nan"),
                "t": float("nan"), "p": float("nan")}
    mean = float(x.mean())
    e = x - mean
    sums = pd.Series(e).groupby(c).sum().to_numpy()
    g = len(sums)
    if g < 2:
        return {"n": n, "clusters": g, "mean": mean, "se": float("nan"), "t": float("nan"),
                "p": float("nan")}
    var = g / (g - 1) * float((sums ** 2).sum()) / n ** 2
    se = math.sqrt(var) if var > 0 else float("nan")
    t = mean / se if se and se > 0 else float("nan")
    p = float(2 * stats.t.sf(abs(t), df=g - 1)) if math.isfinite(t) else float("nan")
    return {"n": n, "clusters": g, "mean": mean, "se": se, "t": t, "p": p}


def prepare_events(events: pd.DataFrame, ts_col: str | None = None) -> pd.DataFrame:
    """Accept signals (`as_of`) or events (`first_public_at`) or any frame with `ts`."""
    df = events.copy()
    if ts_col is None:
        ts_col = next((c for c in ("ts", "as_of", "first_public_at") if c in df.columns), None)
    if ts_col is None:
        raise ValueError("events need a timestamp column: ts, as_of or first_public_at")
    df["ts"] = pd.to_datetime(df[ts_col], utc=True).dt.tz_convert(IST)
    for col in ("isin", "symbol"):
        if col not in df.columns:
            df[col] = None
        df[col] = df[col].where(df[col].notna(), None)
    if "group" not in df.columns:
        df["group"] = df["signal_code"] if "signal_code" in df.columns else "all"
    df["group"] = df["group"].fillna("all").astype(str)
    if "event_id" not in df.columns:
        df["event_id"] = [f"e{i}" for i in range(len(df))]
    return df.reset_index(drop=True)


def event_study(store: Store, events: pd.DataFrame, horizons: Sequence[int] = DEFAULT_HORIZONS,
                benchmark: str = "ew", exchange: str = "NSE", ts_col: str | None = None,
                series: Sequence[str] | None = None,
                bench_series: Sequence[str] | None = ("EQ", "BE"),
                cost_model: IndianDeliveryCosts | None = None,
                slippage: LiquiditySlippage | None = None,
                trade_value: float = 100_000.0) -> EventStudyResult:
    horizons = tuple(sorted({int(h) for h in horizons}))
    ev = prepare_events(events, ts_col)
    ev = ev[ev["isin"].notna() | ev["symbol"].notna()].reset_index(drop=True)
    empty = EventStudyResult(pd.DataFrame(), pd.DataFrame(), pd.DataFrame(), horizons,
                             benchmark)
    if ev.empty:
        return empty
    cost_model = cost_model or IndianDeliveryCosts()
    slippage = slippage or LiquiditySlippage()

    lo = ev["ts"].min().date() - timedelta(days=10)
    hi_needed = ev["ts"].max().date() + timedelta(days=int(max(horizons) * 1.6) + 20)
    cal = Calendar.from_store(store, lo, hi_needed + timedelta(days=30), exchange)
    ev["t0"] = [cal.fill_date(t) for t in ev["ts"]]

    panel = PricePanel.load(store, lo - timedelta(days=120), hi_needed,
                            isins=list(ev["isin"].dropna()),
                            symbols=list(ev.loc[ev["isin"].isna(), "symbol"].dropna()),
                            exchange=exchange, series=series, with_dividends=False)
    bm = build_benchmarks(store, lo - timedelta(days=120), hi_needed, exchange, bench_series)
    if panel.adj_open.empty or bm.empty:
        dropped = ev.assign(reason="no prices loaded")
        return EventStudyResult(pd.DataFrame(), pd.DataFrame(), dropped, horizons, benchmark)
    bidx = bm[f"{benchmark}_index_oo"]
    last_price_day = max(panel.adj_close.index.max(), bm.index.max())
    round_trip = cost_model.round_trip_pct(trade_value) / 100

    rows, dropped = [], []
    for e in ev.itertuples(index=False):
        key = panel.resolve_key(e.isin, e.symbol)
        t0 = e.t0
        entry = _get(panel.adj_open, key, t0)
        if entry is None or entry <= 0:
            dropped.append({"event_id": e.event_id, "isin": e.isin, "symbol": e.symbol,
                            "group": e.group, "ts": e.ts, "t0": t0,
                            "reason": "no bar on entry day" if key in panel.adj_open.columns
                            else "no prices for security"})
            continue
        med = _get(panel.med_value, key, t0)
        cost = round_trip + 2 * slippage.slippage_bps(med, trade_value) / 10_000
        row = {"event_id": e.event_id, "isin": e.isin, "symbol": e.symbol, "group": e.group,
               "ts": e.ts, "t0": t0, "entry": entry, "median_value": med, "cost": cost,
               "stale_exit": False}
        b0 = bidx.get(t0)
        for h in horizons:
            t1 = cal.offset(t0, h)
            if t1 > last_price_day:
                row[f"r_{h}"] = row[f"b_{h}"] = row[f"ar_{h}"] = np.nan
                continue
            exit_px = _get(panel.adj_open, key, t1)
            if exit_px is None:
                prior = panel.adj_close[key].loc[:t1].dropna()
                exit_px = float(prior.iloc[-1]) if not prior.empty else None
                row["stale_exit"] = True
            b1 = bidx.get(t1)
            r = exit_px / entry - 1 if exit_px is not None else np.nan
            b = b1 / b0 - 1 if b0 is not None and b1 is not None else np.nan
            row[f"r_{h}"], row[f"b_{h}"], row[f"ar_{h}"] = r, b, r - b
        rows.append(row)

    table = pd.DataFrame(rows)
    summary = summarize_events(table, horizons) if not table.empty else pd.DataFrame()
    return EventStudyResult(
        events=table, summary=summary, dropped=pd.DataFrame(dropped), horizons=horizons,
        benchmark=benchmark,
        params={"benchmark_source": bm.attrs.get("nifty_source") if benchmark == "nifty"
                else "equal-weight universe", "round_trip_cost": round_trip,
                "trade_value": trade_value, "exchange": exchange})


def summarize_events(table: pd.DataFrame, horizons: Sequence[int]) -> pd.DataFrame:
    out = []
    groups = [("all", table)]
    if table["group"].nunique() > 1:
        groups += list(table.groupby("group"))
    for name, grp in groups:
        months = pd.to_datetime(grp["t0"]).dt.to_period("M").astype(str)
        for h in horizons:
            ar = grp[f"ar_{h}"]
            ok = ar.notna()
            if not ok.any():
                continue
            by_date = clustered_mean(ar[ok], grp.loc[ok, "t0"])
            by_month = clustered_mean(ar[ok], months[ok])
            iid_se = float(ar[ok].std(ddof=1) / math.sqrt(ok.sum())) if ok.sum() > 1 else np.nan
            out.append({
                "group": name, "horizon": h, "n": by_date["n"], "dates": by_date["clusters"],
                "mean_ar": by_date["mean"], "median_ar": float(ar[ok].median()),
                "se_date": by_date["se"], "t_date": by_date["t"], "p_date": by_date["p"],
                "t_month": by_month["t"], "t_iid": by_date["mean"] / iid_se if iid_se else np.nan,
                "hit_rate": float((ar[ok] > 0).mean()),
                "mean_raw": float(grp.loc[ok, f"r_{h}"].mean()),
                "mean_bench": float(grp.loc[ok, f"b_{h}"].mean()),
                "mean_ar_net": by_date["mean"] - float(grp.loc[ok, "cost"].mean()),
            })
    return pd.DataFrame(out)


def _get(frame: pd.DataFrame, key: str, d: date) -> float | None:
    if key not in frame.columns or d not in frame.index:
        return None
    v = frame.at[d, key]
    return None if pd.isna(v) else float(v)
