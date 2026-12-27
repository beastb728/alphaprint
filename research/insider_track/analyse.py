"""Does an insider's earlier record predict how their next buy does?
Mean 60-session return against matched peers (date-clustered t), by record bucket and period.

Usage: python analyse.py buys.parquet
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
df = df[df["mar_60"].notna()].copy()
df["period"] = np.where(df["t0"] < "2024-01-01", "2020-23", "2024-26")
s1 = (df.market_cap_cr.between(500, 2000) & (df.medval_prev >= 1e7) & ~(df.mom_prev < -0.3))


def bucket(n, mean, k=2):
    return np.select([n == 0, n < k, mean > 0.05, mean > 0, mean > -0.05],
                     ["no record yet", f"<{k} past buys", "good (>+5%)", "ok (0 to +5%)",
                      "poor (0 to -5%)"], "bad (<-5%)")


def table(d, col):
    rows = []
    for (per, b), g in d.groupby(["period", col], observed=True):
        out = {"period": per, col: b, "n": len(g), "days": g.t0.nunique()}
        for h in (20, 60):
            c = clustered_mean(g[f"mar_{h}"].clip(-1, 3), g["t0"])
            out[f"+{h}d"] = f"{c['mean'] * 100:+.1f}% ({c['t']:+.1f})"
        out["hit60"] = f"{(g.mar_60 > 0).mean() * 100:.0f}%"
        rows.append(out)
    return pd.DataFrame(rows).to_string(index=False)


for tag, label in (("pc", "same insider, same company"), ("p", "same insider, any company"),
                   ("co", "any insider, same company")):
    df[f"{tag}_b"] = bucket(df[f"{tag}_n"], df[f"{tag}_mean"])
    for name, mask in (("ALL insider buys", slice(None)), ("S1 rule C universe", s1)):
        print(f"\n### {label} | {name}")
        print(table(df[mask] if name != "ALL insider buys" else df, f"{tag}_b"))
