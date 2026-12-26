"""Veto variants for S1 entries: which recent insider sells mark a bad entry?

For every S1 position from s1_exit.py, collect insider sell-days of the same stock disclosed
from `w` calendar days before the buy's as_of up to as_of itself (so a sell disclosed with the
buy counts; one disclosed later does not). Compare the full 60-day hold of entries with such a
sell against entries with none, in 2020-23 and 2024-26.

Usage: python veto.py <out_prefix>_positions.parquet sells.parquet
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

pos = pd.read_parquet(sys.argv[1])
sells = pd.read_parquet(sys.argv[2])
sells["ts"] = pd.to_datetime(sells["ts"]).dt.tz_convert("Asia/Kolkata")
pos["as_of"] = pd.to_datetime(pos["as_of"]).dt.tz_convert("Asia/Kolkata")
by = {k: g for k, g in sells.groupby("isin")}


def window(w):
    """Aggregates of sells disclosed in [as_of - w days, as_of] for every position."""
    out = []
    for r in pos.itertuples(index=False):
        g = by.get(r.isin)
        if g is not None:
            g = g[(g.ts <= r.as_of) & (g.ts >= r.as_of - pd.Timedelta(days=w))]
        if g is None or g.empty:
            out.append({"core_value": 0.0, "esop_days": 0, "core_days": 0, "promoter": False,
                        "dir_kmp": False, "max_frac": 0.0, "pct_mcap": 0.0})
            continue
        c = g[g.n_core > 0]
        out.append({"core_value": float(c.value.sum()), "core_days": len(c),
                    "esop_days": int((g.n_core == 0).sum()),
                    "promoter": bool(c.has_promoter.fillna(False).any()),
                    "dir_kmp": bool((c.has_director.fillna(False)
                                     | c.has_kmp.fillna(False)).any()),
                    "max_frac": float(c.frac_sold.max()) if len(c) else 0.0,
                    "pct_mcap": float(c.value_pct_mcap.sum()) if len(c) else 0.0})
    return pd.DataFrame(out, index=pos.index)


def cm(g, col):
    m = g[[col, "t0"]].dropna()
    return clustered_mean(m[col].tolist(), m["t0"].tolist())


def line(label, mask, base):
    row = {"veto": label}
    for per in ("2020-23", "2024-26"):
        pm = pos.period == per
        a, b = cm(pos[mask & pm], "mar_60"), cm(pos[base & pm], "mar_60")
        d = a["mean"] - b["mean"]
        row[f"n {per}"] = int((mask & pm).sum())
        row[f"share {per}"] = f"{(mask & pm).sum() / pm.sum() * 100:.0f}%"
        row[f"vetoed vs peers {per}"] = f"{a['mean'] * 100:+.2f}"
        row[f"kept {per}"] = f"{b['mean'] * 100:+.2f}"
        row[f"gap {per}"] = f"{d * 100:+.2f} ({d / np.hypot(a['se'], b['se']):+.1f})"
    return row


pd.set_option("display.width", 250)
rows = []
for w in (0, 7, 30, 60, 90, 180):
    a = window(w)
    any_core = a.core_days > 0
    rows.append(line(f"any core sell, {w}d", any_core, ~any_core))
    if w == 0:
        A0 = a
    if w == 30:
        A = a
print("Window length (calendar days before the buy, buy day included):")
print(pd.DataFrame(rows).to_string(index=False))

a = A
anyc = a.core_days > 0
none = (a.core_days == 0) & (a.esop_days == 0)
net = pos.buy_value - a.core_value
rows = [
    line("any core sell", anyc, ~anyc),
    line("ESOP-only sells", (a.core_days == 0) & (a.esop_days > 0), none),
    line("core sell < Rs10 L total", anyc & (a.core_value < 1e6), ~anyc),
    line("core sell >= Rs10 L total", a.core_value >= 1e6, ~anyc),
    line("core sell >= Rs1 Cr total", a.core_value >= 1e7, ~anyc),
    line("core sells exceed the buy (net seller)", anyc & (net < 0), ~anyc),
    line("core sells below the buy (net buyer)", anyc & (net >= 0), ~anyc),
    line("promoter/group sold", anyc & a.promoter, ~anyc),
    line("no promoter, director/KMP sold", anyc & ~a.promoter & a.dir_kmp, ~anyc),
    line("only designated/other sold", anyc & ~a.promoter & ~a.dir_kmp, ~anyc),
    line("seller sold >= half own holding", anyc & (a.max_frac >= 0.5), ~anyc),
    line("2+ sell-days in window", a.core_days >= 2, ~anyc),
    line("promoter/group sold >= Rs10 L", anyc & a.promoter & (a.core_value >= 1e6), ~anyc),
]
print("\n30-day window, by kind of sell (gap: vetoed minus entries with no core sell):")
print(pd.DataFrame(rows).to_string(index=False))

same = A0.core_days > 0
prom = A.promoter
rule = prom | same
print("\nCandidate veto rules (gap: vetoed minus all entries kept by the rule):")
print(pd.DataFrame([
    line("V1: promoter/group core sell in 30d", prom, ~prom),
    line("V2: any core sell on the buy's day", same, ~same),
    line("V1 or V2", rule, ~rule),
    line("any core sell in 30d", A.core_days > 0, A.core_days == 0),
]).to_string(index=False))
