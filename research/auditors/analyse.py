"""Mean returns after auditor resignations against matched peers (mar_) and raw (ar_),
date-clustered t in brackets, by period and group.

Usage: python analyse.py matched.parquet
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
df["t0"] = pd.to_datetime(df["t0"])
H = (1, 5, 20, 60)
for c in [f"mar_{h}" for h in H]:
    df[c] = df[c].clip(df[c].quantile(0.01), df[c].quantile(0.99))
df["period"] = np.where(df["t0"] < "2024-01-01", "2020-23", "2024-26")
df["mcap_b"] = pd.cut(df["market_cap_cr"], [0, 500, 2000, 10000, np.inf],
                      labels=["<500Cr", "500-2kCr", "2k-10kCr", ">10kCr"])
df["liquid"] = np.where(df["med_value"] >= 1e7, ">=Rs1Cr/day", "<Rs1Cr/day")
df["kind"] = np.where(df["board_meeting"], "board-meeting notice", "resignation filed")
df["repeat"] = np.where(df["repeat_365"], "2nd+ in a year", "first in a year")
df["prior_b"] = pd.cut(df["ret63"], [-np.inf, -0.2, 0.2, np.inf],
                       labels=["fell >20%", "flat", "rose >20%"])


def row(g):
    out = {"n": len(g)}
    for h in H:
        r = clustered_mean(g[f"mar_{h}"], g["t0"])
        out[f"+{h}d"] = f"{r['mean'] * 100:+.1f}% ({r['t']:+.1f})" if r["n"] > 2 else "-"
    return pd.Series(out)


for col in [None, "reason", "kind", "repeat", "mcap_b", "liquid", "prior_b", "cfo_too"]:
    keys = ["period"] if col is None else ["period", col]
    print(f"\n### by {col or 'period'}")
    print(df.groupby(keys, observed=True).apply(row, include_groups=False).to_string())
