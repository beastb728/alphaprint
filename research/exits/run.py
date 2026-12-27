"""One exit-rule backtest of S1 -> one JSON line appended to research/exits/results.jsonl.

Usage: python run.py <label> [hold=N] [stop=0.15] [trail=0.20]
  hold   S1 hold in trading days (production: 60)
  stop   sell at the next open after a close this far below the buy price
  trail  sell at the next open after a close this far below the best close since buying
Stops are checked on closes only and filled at the next open, as a person could do it.
Runs signals run `full1` (S1-S6) on data/research/full.duckdb, 2020-01-01..2026-12-24, with
the default BacktestConfig (20 positions, 10% each).
"""
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

import alphaprint.backtest.engine as E
from alphaprint.backtest.engine import BacktestConfig, run_backtest
from alphaprint.core.store import Store

STORE = "data/research/full.duckdb"
START, END, SPLIT = date(2020, 1, 1), date(2026, 12, 24), date(2023, 12, 29)
OUT = Path(__file__).parent / "results.jsonl"

label = sys.argv[1]
kv = dict(a.split("=") for a in sys.argv[2:])
HOLD = int(kv["hold"]) if "hold" in kv else None
STOP = float(kv.get("stop", 0))
TRAIL = float(kv.get("trail", 0))

_peak: dict[tuple, float] = {}  # keyed by stock and buy date, not object id (ids get reused)
_orig_mark = E.Simulator._mark


def _mark(self, day):
    _orig_mark(self, day)
    for pos in self.book.positions.values():
        if pos.exit_reason or pos.last_mark != day or pos.entry_price <= 0:
            continue
        k = (pos.key, pos.entry_date)
        _peak[k] = max(_peak.get(k, pos.entry_price), pos.last_price)
        if STOP and pos.last_price / pos.entry_price - 1 <= -STOP:
            pos.exit_reason = "stop"
        elif TRAIL and pos.last_price / _peak[k] - 1 <= -TRAIL:
            pos.exit_reason = "trail"


E.Simulator._mark = _mark

cfg = BacktestConfig()
with Store(STORE, read_only=True) as st:
    sigs = st.signals(run_id="full1").copy()
    if HOLD:
        s1 = (sigs["signal_code"] == "S1") & (sigs["kind"] == "long_entry")
        sigs.loc[s1, "hold_days"] = HOLD
    res = run_backtest(st, START, END, signals=sigs, run_id="full1", config=cfg)

eq = res.equity["equity"].astype(float)
eq.index = pd.to_datetime(eq.index)
cap = cfg.initial_capital


def cagr(a, b, v0, v1):
    return (v1 / v0) ** (365.25 / (pd.Timestamp(b) - pd.Timestamp(a)).days) - 1


def mdd(s):
    return float((s / s.cummax() - 1).min())


def sharpe(s):
    r = s.pct_change().dropna()
    return float(r.mean() / r.std() * np.sqrt(252)) if r.std() > 0 else 0.0


split = pd.Timestamp(SPLIT)
a, b = eq[eq.index <= split], eq[eq.index >= split]
v_split = float(a.iloc[-1])
ye = eq.groupby(eq.index.year).last()
yearly = ye / pd.concat([pd.Series([cap], index=[ye.index.min() - 1]), ye]).shift(1).dropna().values - 1
t = res.trades
reasons = t["exit_reason"].value_counts().to_dict() if len(t) and "exit_reason" in t else {}
row = {
    "label": label, "hold": HOLD or 60, "stop": STOP, "trail": TRAIL,
    "cagr": round(cagr(START, END, cap, float(eq.iloc[-1])) * 100, 1),
    "cagr_a": round(cagr(START, SPLIT, cap, v_split) * 100, 1),
    "cagr_b": round(cagr(SPLIT, END, v_split, float(eq.iloc[-1])) * 100, 1),
    "mdd": round(mdd(eq) * 100, 1), "mdd_a": round(mdd(a) * 100, 1), "mdd_b": round(mdd(b) * 100, 1),
    "sharpe": round(sharpe(eq), 2), "sharpe_a": round(sharpe(a), 2), "sharpe_b": round(sharpe(b), 2),
    "years": {int(k): round(float(v) * 100, 1) for k, v in yearly.items()},
    "trades": len(t), "exits": {str(k): int(v) for k, v in reasons.items()},
}
with OUT.open("a") as f:
    f.write(json.dumps(row) + "\n")
print(json.dumps(row))
