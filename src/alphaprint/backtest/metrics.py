"""Performance metrics for a backtest and its benchmarks."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pandas as pd

TRADING_DAYS = 252


def _years(index: pd.Index) -> float:
    if len(index) < 2:
        return 0.0
    days = (pd.Timestamp(index[-1]) - pd.Timestamp(index[0])).days
    return max(days / 365.25, 1 / 365.25)


def cagr(curve: pd.Series) -> float:
    curve = curve.dropna()
    if len(curve) < 2 or curve.iloc[0] <= 0 or curve.iloc[-1] <= 0:
        return float("nan")
    return (curve.iloc[-1] / curve.iloc[0]) ** (1 / _years(curve.index)) - 1


def max_drawdown(curve: pd.Series) -> tuple[float, Any, Any]:
    """Largest peak-to-trough fall (negative number), with the peak and trough dates."""
    curve = curve.dropna()
    if curve.empty:
        return float("nan"), None, None
    peak = curve.cummax()
    dd = curve / peak - 1
    trough = dd.idxmin()
    peak_date = curve.loc[:trough].idxmax()
    return float(dd.min()), peak_date, trough


def performance(curve: pd.Series, rf: float = 0.0) -> dict[str, float]:
    """CAGR, annualised volatility, Sharpe (excess over `rf` a year), max drawdown, Calmar."""
    curve = curve.dropna()
    rets = curve.pct_change(fill_method=None).dropna()
    vol = float(rets.std(ddof=1) * math.sqrt(TRADING_DAYS)) if len(rets) > 1 else float("nan")
    daily_rf = (1 + rf) ** (1 / TRADING_DAYS) - 1
    excess = rets - daily_rf
    sd = excess.std(ddof=1) if len(excess) > 1 else float("nan")
    sharpe = (float(excess.mean() / sd * math.sqrt(TRADING_DAYS))
              if sd and sd > 1e-12 else float("nan"))
    mdd, peak, trough = max_drawdown(curve)
    g = cagr(curve)
    return {
        "total_return": float(curve.iloc[-1] / curve.iloc[0] - 1) if len(curve) > 1 else 0.0,
        "cagr": g, "volatility": vol, "sharpe": sharpe, "max_drawdown": mdd,
        "max_dd_peak": peak, "max_dd_trough": trough,
        "calmar": g / abs(mdd) if mdd and mdd < 0 and not math.isnan(g) else float("nan"),
    }


def relative(strategy: pd.Series, bench: pd.Series) -> dict[str, float]:
    """Beta, annualised alpha (CAPM, no rf), correlation and information ratio from daily
    returns on common dates."""
    df = pd.concat([strategy, bench], axis=1, keys=["s", "b"]).dropna()
    if len(df) < 3 or not df["b"].var() > 1e-16:
        return {"beta": float("nan"), "alpha": float("nan"), "correlation": float("nan"),
                "info_ratio": float("nan")}
    beta = float(df["s"].cov(df["b"]) / df["b"].var())
    alpha = float((df["s"].mean() - beta * df["b"].mean()) * TRADING_DAYS)
    active = df["s"] - df["b"]
    te = active.std(ddof=1) * math.sqrt(TRADING_DAYS)
    return {"beta": beta, "alpha": alpha, "correlation": float(df["s"].corr(df["b"])),
            "info_ratio": float(active.mean() * TRADING_DAYS / te) if te > 0 else float("nan")}


def round_trips(trades: pd.DataFrame) -> pd.DataFrame:
    """Merge partial sells of one position (same stock and entry day) into one round trip."""
    if trades is None or trades.empty:
        return pd.DataFrame(columns=["key", "signal_code", "entry_date", "exit_date", "pnl",
                                     "buy_cost", "return", "holding_days", "exit_reason"])
    g = trades.groupby(["key", "entry_date", "signal_code"], as_index=False, sort=False)
    out = g.agg(symbol=("symbol", "first"), exit_date=("exit_date", "max"),
                pnl=("pnl", "sum"), buy_cost=("buy_cost", "sum"),
                taxable_gain=("taxable_gain", "sum"), holding_days=("holding_days", "max"),
                exit_reason=("exit_reason", "last"), stale_exit=("stale_exit", "max"))
    out["return"] = out["pnl"] / out["buy_cost"].where(out["buy_cost"] > 0)
    return out.sort_values(["entry_date", "key"]).reset_index(drop=True)


def independent_events(rt: pd.DataFrame) -> dict[str, int]:
    """How many independent bets the trades amount to.

    - trades: round trips.
    - stocks: distinct securities.
    - entry_days: distinct entry dates (same-day entries share market news).
    - episodes: round trips in the same stock merged when one starts before the previous one
      in that stock has ended (back-to-back signals on one stock are one bet).
    - independent: the smaller of entry_days and episodes, the count to quote.
    """
    if rt is None or rt.empty:
        return {"trades": 0, "stocks": 0, "entry_days": 0, "episodes": 0, "independent": 0}
    episodes = 0
    for _, grp in rt.sort_values("entry_date").groupby("key"):
        last_exit = None
        for row in grp.itertuples(index=False):
            if last_exit is None or row.entry_date > last_exit:
                episodes += 1
                last_exit = row.exit_date
            else:
                last_exit = max(last_exit, row.exit_date)
    entry_days = int(rt["entry_date"].nunique())
    return {"trades": len(rt), "stocks": int(rt["key"].nunique()), "entry_days": entry_days,
            "episodes": episodes, "independent": min(entry_days, episodes)}


def attribution(trades: pd.DataFrame, initial_capital: float) -> pd.DataFrame:
    """Per-signal results from round trips (pnl after costs, slippage and dividends, before
    capital-gains tax)."""
    rt = round_trips(trades)
    if rt.empty:
        return pd.DataFrame()
    rows = []
    for code, grp in rt.groupby("signal_code"):
        ev = independent_events(grp)
        rows.append({
            "signal_code": code, "trades": len(grp), "independent": ev["independent"],
            "hit_rate": float((grp["pnl"] > 0).mean()),
            "mean_return": float(grp["return"].mean()),
            "median_return": float(grp["return"].median()),
            "total_pnl": float(grp["pnl"].sum()),
            "pnl_pct_capital": float(grp["pnl"].sum() / initial_capital),
            "avg_holding_days": float(grp["holding_days"].mean()),
        })
    return pd.DataFrame(rows).sort_values("total_pnl", ascending=False).reset_index(drop=True)


def summarize(result: Any, rf: float = 0.065) -> dict[str, Any]:
    """Headline metrics for a `BacktestResult`. `rf` is the annual risk-free rate for Sharpe
    (Indian 91-day T-bills ran about 6.5% in 2026)."""
    eq = result.equity
    if eq is None or eq.empty:
        return {}
    curve = eq["equity"].astype(float)
    curve.index = pd.to_datetime(curve.index)
    start_curve = pd.concat([pd.Series([result.config.initial_capital],
                                       index=[curve.index[0] - pd.Timedelta(days=1)]), curve])
    perf = performance(start_curve, rf)
    years = _years(start_curve.index)

    pretax = start_curve + pd.concat([pd.Series([0.0], index=start_curve.index[:1]),
                                      eq["cum_tax"].set_axis(curve.index)])
    gross = pretax + pd.concat([pd.Series([0.0], index=start_curve.index[:1]),
                                (eq["cum_costs"] + eq["cum_slippage"]).set_axis(curve.index)])
    m: dict[str, Any] = dict(perf)
    m["final_equity"] = float(curve.iloc[-1])
    m["years"] = years
    m["cagr_pretax"] = cagr(pretax)
    m["cagr_before_costs"] = cagr(gross)
    m["tax_drag"] = m["cagr_pretax"] - perf["cagr"]
    m["cost_drag"] = m["cagr_before_costs"] - m["cagr_pretax"]
    avg_eq = float(curve.mean())
    m["total_costs"] = float(eq["cum_costs"].iloc[-1])
    m["total_slippage"] = float(eq["cum_slippage"].iloc[-1])
    m["total_tax"] = float(eq["cum_tax"].iloc[-1])
    m["total_dividends"] = float(eq["cum_dividends"].iloc[-1])
    m["costs_pct_avg_equity_pa"] = (m["total_costs"] + m["total_slippage"]) / avg_eq / years
    traded = float(result.fills["value"].sum()) if not result.fills.empty else 0.0
    m["turnover_pa"] = traded / 2 / avg_eq / years if years else float("nan")
    m["avg_gross_exposure"] = float((eq["gross"] / eq["equity"]).mean())
    m["avg_positions"] = float(eq["positions"].mean())

    rt = round_trips(result.trades)
    m["hit_rate"] = float((rt["pnl"] > 0).mean()) if not rt.empty else float("nan")
    m["mean_trade_return"] = float(rt["return"].mean()) if not rt.empty else float("nan")
    m["avg_holding_days"] = float(rt["holding_days"].mean()) if not rt.empty else float("nan")
    m["events"] = independent_events(rt)
    m["entries_skipped"] = len(result.skipped)

    bm = result.benchmarks
    if bm is not None and not bm.empty:
        sret = curve.pct_change(fill_method=None)
        for name in ("ew", "nifty"):
            if f"{name}_ret" not in bm:
                continue
            b = bm[f"{name}_ret"].copy()
            b.index = pd.to_datetime(b.index)
            b = b.reindex(curve.index).fillna(0.0)
            bcurve = pd.concat([pd.Series([1.0], index=start_curve.index[:1]),
                                (1 + b).cumprod()])
            bp = performance(bcurve, rf)
            m[f"bench_{name}"] = bp
            m[f"rel_{name}"] = relative(sret, b)
            m[f"excess_cagr_{name}"] = perf["cagr"] - bp["cagr"]
    return m


def yearly_returns(result: Any) -> pd.DataFrame:
    """Calendar-year returns of the strategy and the benchmarks."""
    eq = result.equity
    if eq is None or eq.empty:
        return pd.DataFrame()
    curve = eq["equity"].astype(float)
    curve.index = pd.to_datetime(curve.index)
    base = pd.Series([result.config.initial_capital], index=[curve.index[0] - pd.Timedelta(1, "D")])
    curve = pd.concat([base, curve])
    out = pd.DataFrame({"strategy": curve.groupby(curve.index.year).last()})
    out["strategy"] = out["strategy"] / out["strategy"].shift(1).fillna(curve.iloc[0]) - 1
    bm = result.benchmarks
    if bm is not None and not bm.empty:
        for name in ("ew", "nifty"):
            if f"{name}_ret" in bm:
                r = bm[f"{name}_ret"].copy()
                r.index = pd.to_datetime(r.index)
                r = r.reindex(curve.index[1:]).fillna(0.0)
                out[name] = (1 + r).groupby(r.index.year).prod() - 1
    out.index.name = "year"
    return out.replace([np.inf, -np.inf], np.nan)
