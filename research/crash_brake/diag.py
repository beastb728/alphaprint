"""Trade-level check: in the baseline backtest, how did S1 trades entered while each brake
was on compare with the rest? Also each trade's excess over NIFTY 500 for the same days.
Writes research/crash_brake/diag.json."""
import json
import sys
from datetime import date
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
from brake import STORE, closes, on_for_open  # noqa: E402

from alphaprint.backtest.engine import run_backtest  # noqa: E402
from alphaprint.core.store import Store  # noqa: E402

RULES = ["ma:N500:200", "ma:SC250:200", "ma:N500:100", "dd:N500:10", "dd:SC250:20",
         "ret:N500:20:5", "rel:200"]
SPLIT = date(2023, 12, 29)
c = closes()["N500"]
c.index = pd.to_datetime(c.index)
with Store(STORE, read_only=True) as st:
    res = run_backtest(st, date(2020, 1, 1), date(2026, 12, 24), run_id="full1")
t = res.trades
t = t[(t["signal_code"] == "S1") & ~t["partial"]].copy()
t["entry_date"] = pd.to_datetime(t["entry_date"])
t["exit_date"] = pd.to_datetime(t["exit_date"])
idx = c.reindex(sorted(set(t["entry_date"]) | set(t["exit_date"])), method="ffill")
t["mkt"] = idx.loc[t["exit_date"]].values / idx.loc[t["entry_date"]].values - 1
t["excess"] = t["return"] - t["mkt"]
t["period"] = ["2020–23" if d.date() <= SPLIT else "2024–26" for d in t["entry_date"]]
days = sorted(d.date() for d in t["entry_date"].unique())
out = {}
for r in RULES:
    on = on_for_open(r, days)
    t["on"] = [bool(on[d.date()]) for d in t["entry_date"]]
    g = t.groupby(["period", "on"]).agg(n=("return", "size"), mean_ret=("return", "mean"),
                                         median_ret=("return", "median"),
                                         hit=("return", lambda x: (x > 0).mean()),
                                         mean_excess=("excess", "mean"))
    out[r] = {f"{p}|{'on' if o else 'off'}": {k: round(float(v), 4) for k, v in row.items()}
              for (p, o), row in g.iterrows()}
    print(r)
    print(g.round(3))
(Path(__file__).parent / "diag.json").write_text(json.dumps(out, indent=1))
