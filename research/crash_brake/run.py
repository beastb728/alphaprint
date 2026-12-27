"""One crash-brake backtest -> one JSON line appended to research/crash_brake/results.jsonl.

Usage: python run.py <label> <rule> <mode>
  rule: see brake.py ("none" = baseline)
  mode: skip         drop S1 long_entry signals whose fill open falls while the brake is on
        thr<g>       market throttle: gross exposure capped at g (e.g. thr0.5) while on
        skip+thr<g>  both
Runs signals run `full1` (S1-S6) on data/research/full.duckdb, 2020-01-01..2026-12-24,
with the default BacktestConfig (20 positions, 10% each).
"""
import json
import sys
from datetime import date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from brake import STORE, closes, on_for_open  # noqa: E402

from alphaprint.backtest.data import Calendar  # noqa: E402
from alphaprint.backtest.engine import BacktestConfig, run_backtest  # noqa: E402
from alphaprint.core.store import Store  # noqa: E402

IST = "Asia/Kolkata"
START, END, SPLIT = date(2020, 1, 1), date(2026, 12, 24), date(2023, 12, 29)
OUT = Path(__file__).parent / "results.jsonl"

label, rule, mode = sys.argv[1:4]
cfg = BacktestConfig()
closes()  # read index closes before the main store connection opens
with Store(STORE, read_only=True) as st:
    sigs = st.signals(run_id="full1")
    cal = Calendar.from_store(st, START - timedelta(days=10), END + timedelta(days=200))
    days = cal.between(START, END)
    on = on_for_open(rule, days)

    sigs = sigs.copy()
    is_s1 = (sigs["signal_code"] == "S1") & (sigs["kind"] == "long_entry")
    fills = pd.Series([cal.fill_date(t) for t in pd.to_datetime(sigs["as_of"])], index=sigs.index)
    braked = is_s1 & fills.map(lambda d: bool(on.get(d, False)))
    skipped = sigs[braked]
    if "skip" in mode:
        sigs = sigs[~braked]

    if "thr" in mode:
        g = float(mode.split("thr")[1])
        # contiguous runs of brake-on opens -> one market throttle window each
        rows, run_start, prev = [], None, None
        for d in days + [None]:
            if d is not None and on.get(d, False):
                if run_start is None:
                    run_start = d
                prev = d
                continue
            if run_start is not None:
                # signal after the close before run_start -> fills at run_start's open;
                # expires just after prev's open -> last throttled open is prev
                before = days[days.index(run_start) - 1] if days.index(run_start) else run_start
                rows.append({
                    "run_id": "brake", "signal_code": "BRK", "kind": "throttle",
                    "as_of": pd.Timestamp(datetime.combine(before, time(16, 0))).tz_localize(IST),
                    "isin": None, "symbol": None, "strength": g, "hold_days": None,
                    "expires_at": pd.Timestamp(datetime.combine(prev, time(10, 0))
                                               ).tz_localize(IST),
                    "reason": f"crash brake {rule}", "event_ids": [], "asset_class": "in_equity"})
                run_start = None
        if rows:
            sigs = pd.concat([sigs, pd.DataFrame(rows)], ignore_index=True)

    res = run_backtest(st, START, END, signals=sigs, run_id="full1", config=cfg)

eq = res.equity["equity"].astype(float)
eq.index = pd.to_datetime(eq.index)
cap = cfg.initial_capital
split = pd.Timestamp(SPLIT)


def cagr(a, b, v0, v1):
    yrs = (pd.Timestamp(b) - pd.Timestamp(a)).days / 365.25
    return (v1 / v0) ** (1 / yrs) - 1


def mdd(s):
    return float((s / s.cummax() - 1).min())


def sharpe(s):
    r = s.pct_change().dropna()
    return float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else 0.0


a, b = eq[eq.index <= split], eq[eq.index >= split]
v_split = float(a.iloc[-1])
yearly = eq.groupby(eq.index.year).last() / pd.concat(
    [pd.Series([cap], index=[eq.index.year.min() - 1]), eq.groupby(eq.index.year).last()]
).shift(1).dropna().values - 1
on_days = pd.Series(on)
on_a = on_days[[d <= SPLIT for d in on_days.index]]
on_b = on_days[[d > SPLIT for d in on_days.index]]
t = res.trades
s1 = t[t["signal_code"] == "S1"] if len(t) else t
sk_dates = fills[braked]
row = {
    "label": label, "rule": rule, "mode": mode,
    "cagr": round(cagr(START, END, cap, float(eq.iloc[-1])) * 100, 1),
    "cagr_a": round(cagr(START, SPLIT, cap, v_split) * 100, 1),
    "cagr_b": round(cagr(SPLIT, END, v_split, float(eq.iloc[-1])) * 100, 1),
    "mdd": round(mdd(eq) * 100, 1), "mdd_a": round(mdd(a) * 100, 1),
    "mdd_b": round(mdd(b) * 100, 1),
    "sharpe": round(sharpe(eq), 2), "sharpe_a": round(sharpe(a), 2),
    "sharpe_b": round(sharpe(b), 2),
    "years": {int(k): round(float(v) * 100, 1) for k, v in yearly.items()},
    "on_a": round(float(on_a.mean()) * 100, 1), "on_b": round(float(on_b.mean()) * 100, 1),
    "skip_a": int((sk_dates <= SPLIT).sum()) if "skip" in mode else 0,
    "skip_b": int((sk_dates > SPLIT).sum()) if "skip" in mode else 0,
    "braked_s1_a": int((sk_dates <= SPLIT).sum()), "braked_s1_b": int((sk_dates > SPLIT).sum()),
    "s1_trades": len(s1),
}
with OUT.open("a") as f:
    f.write(json.dumps(row) + "\n")
print(json.dumps(row), flush=True)
