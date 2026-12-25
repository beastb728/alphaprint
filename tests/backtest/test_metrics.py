import math
from datetime import date

import pandas as pd
import pytest

from alphaprint.backtest.benchmark import build_benchmarks
from alphaprint.backtest.engine import run_backtest
from alphaprint.backtest.metrics import (
    attribution,
    cagr,
    independent_events,
    max_drawdown,
    performance,
    round_trips,
    summarize,
    yearly_returns,
)
from alphaprint.core.timeutil import ist

from .conftest import add_stock, config, sig


def test_cagr_and_drawdown():
    idx = pd.to_datetime(["2025-01-01", "2026-01-01"])
    assert cagr(pd.Series([100.0, 121.0], index=idx)) == pytest.approx(0.21, abs=0.001)
    curve = pd.Series([100, 120, 90, 95, 130], index=pd.date_range("2026-01-01", periods=5))
    dd, peak, trough = max_drawdown(curve)
    assert dd == pytest.approx(-0.25)
    assert peak == pd.Timestamp("2026-01-02") and trough == pd.Timestamp("2026-01-03")


def test_sharpe_and_volatility():
    rets = [0.01, -0.005] * 126
    levels = [1.0, *(1 + pd.Series(rets)).cumprod()]
    curve = pd.Series(levels, index=pd.bdate_range("2025-01-01", periods=len(levels)))
    p = performance(curve, rf=0.0)
    daily = pd.Series(rets)
    assert p["volatility"] == pytest.approx(daily.std() * math.sqrt(252), rel=0.01)
    assert p["sharpe"] == pytest.approx(daily.mean() / daily.std() * math.sqrt(252), rel=0.01)


def _trades():
    rows = [
        # Partial then full sell of one position: one round trip.
        ("A", date(2026, 1, 5), date(2026, 1, 20), 100.0, 1000.0, "S1"),
        ("A", date(2026, 1, 5), date(2026, 2, 2), 50.0, 1000.0, "S1"),
        # Overlapping second bet in A: same episode.
        ("A", date(2026, 1, 25), date(2026, 3, 1), -30.0, 1000.0, "S1"),
        ("B", date(2026, 1, 5), date(2026, 2, 2), -10.0, 1000.0, "S2"),
        ("C", date(2026, 3, 9), date(2026, 4, 2), 40.0, 1000.0, "S2"),
    ]
    return pd.DataFrame([{"key": k, "symbol": k, "entry_date": e, "exit_date": x, "pnl": p,
                          "buy_cost": c, "taxable_gain": p, "holding_days": 10,
                          "exit_reason": "hold_days", "stale_exit": False,
                          "signal_code": code} for k, e, x, p, c, code in rows])


def test_round_trips_and_independent_events():
    rt = round_trips(_trades())
    assert len(rt) == 4
    a = rt[(rt["key"] == "A") & (rt["entry_date"] == date(2026, 1, 5))].iloc[0]
    assert a["pnl"] == 150.0 and a["buy_cost"] == 2000.0
    ev = independent_events(rt)
    assert ev == {"trades": 4, "stocks": 3, "entry_days": 3, "episodes": 3, "independent": 3}


def test_attribution_by_signal():
    att = attribution(_trades(), initial_capital=10_000).set_index("signal_code")
    assert att.loc["S1", "trades"] == 2 and att.loc["S1", "total_pnl"] == 120.0
    assert att.loc["S2", "hit_rate"] == 0.5
    assert att.loc["S1", "pnl_pct_capital"] == pytest.approx(0.012)


def test_summary_with_benchmarks(store):
    for i, s in enumerate(["AAA", "BBB", "CCC"]):
        add_stock(store, s, base=100.0 + i, drift=0.002 * (i + 1))
    signals = [sig("S1", "long_entry", ist(2026, 2, 16, 21), "CCC", hold_days=20)]
    start, end = date(2026, 2, 2), date(2026, 4, 30)
    res = run_backtest(store, start, end, signals=signals, config=config())
    res.benchmarks = build_benchmarks(store, start, end, top_n=2)
    m = summarize(res)
    assert m["events"]["trades"] == 1
    assert m["hit_rate"] == 1.0
    assert m["cost_drag"] > 0
    assert m["cagr_before_costs"] > m["cagr_pretax"] >= m["cagr"]
    assert m["turnover_pa"] > 0
    assert "bench_ew" in m and "bench_nifty" in m
    # The equal-weight universe of three steady risers beats cash.
    assert m["bench_ew"]["cagr"] > 0
    yr = yearly_returns(res)
    assert list(yr.columns) == ["strategy", "ew", "nifty"]


def test_equal_weight_benchmark_handles_splits(store):
    isin = add_stock(store, "SPL", price_fn=lambda i, d: (
        (500.0 if d < date(2026, 3, 2) else 100.0),) * 2)
    store.upsert_corporate_actions(pd.DataFrame([{
        "isin": isin, "symbol": "SPL", "ex_date": date(2026, 3, 2), "action_type": "split",
        "adj_factor": 0.2}]))
    bm = build_benchmarks(store, date(2026, 1, 1), date(2026, 4, 30))
    assert bm["ew_ret"].abs().max() == pytest.approx(0.0)
    assert bm["ew_index"].iloc[-1] == pytest.approx(1.0)
