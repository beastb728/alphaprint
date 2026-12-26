"""One backtest -> one JSON line. Usage: python bt.py store run_id label [key=value ...]
keys: max_positions, cost_x (multiplies charges and slippage)"""
import json
import sys
from datetime import date

import numpy as np

from alphaprint.backtest.costs import IndianDeliveryCosts, LiquiditySlippage
from alphaprint.backtest.engine import BacktestConfig, run_backtest
from alphaprint.core.store import Store

path, run_id, label = sys.argv[1:4]
kv = dict(a.split("=") for a in sys.argv[4:])
cost_x = float(kv.get("cost_x", 1))


class Scaled:
    def __init__(self, inner, x):
        self._inner, self._x = inner, x

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def fill_cost(self, *a, **k):
        return self._inner.fill_cost(*a, **k) * self._x

    def fill_price(self, side, px, med, value):
        base = self._inner.fill_price(side, px, med, value)
        return px + (base - px) * self._x


cfg = BacktestConfig(max_positions=int(kv.get("max_positions", 20)))
if cost_x != 1:
    cfg = BacktestConfig(max_positions=cfg.max_positions,
                         cost_model=Scaled(IndianDeliveryCosts(), cost_x),
                         slippage=Scaled(LiquiditySlippage(), cost_x))
with Store(path, read_only=True) as st:
    res = run_backtest(st, date(2020, 1, 1), date(2026, 12, 24), run_id=run_id, config=cfg)
eq = res.equity["equity"].astype(float)
eq.index = [np.datetime64(d) for d in eq.index]
cap = cfg.initial_capital


def cagr(a, b, v0, v1):
    yrs = (np.datetime64(b) - np.datetime64(a)).astype(int) / 365.25
    return (v1 / v0) ** (1 / yrs) - 1


split = np.datetime64("2023-12-29")
v_split = float(eq[eq.index <= split].iloc[-1])
dd = float((eq / eq.cummax() - 1).min())
t = res.trades
s1 = t[t["signal_code"] == "S1"] if "signal_code" in t else t
print(json.dumps({
    "label": label, "run": run_id,
    "cagr": round(cagr("2020-01-01", "2026-12-24", cap, float(eq.iloc[-1])) * 100, 1),
    "cagr_2020_23": round(cagr("2020-01-01", "2023-12-29", cap, v_split) * 100, 1),
    "cagr_2024_26": round(cagr("2023-12-29", "2026-12-24", v_split, float(eq.iloc[-1])) * 100, 1),
    "max_dd": round(dd * 100, 1), "s1_trades": len(s1),
}), flush=True)
