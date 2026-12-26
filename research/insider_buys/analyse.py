"""Group the insider-buy table and print mean abnormal returns with date-clustered t.

Usage: python analyse.py buys.parquet [period]   period: all | disc (2020-23) | hold (2024+)
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
period = sys.argv[2] if len(sys.argv) > 2 else "all"
PRE = sys.argv[3] if len(sys.argv) > 3 else "ar"
COLS = sys.argv[4].split(",") if len(sys.argv) > 4 else None
if period == "disc":
    df = df[df["t0"] < "2024-01-01"]
elif period == "hold":
    df = df[df["t0"] >= "2024-01-01"]

H = (1, 5, 20, 60) if PRE == "ar" else (5, 20, 60)


def who(r):
    p, d, o = r.has_promoter, r.has_director_kmp, r.has_other
    if p and not d:
        return "promoter(+other)" if o else "promoter only"
    if d and not p:
        return "director/kmp(+other)" if o else "director/kmp only"
    if p and d:
        return "promoter+director"
    return "other only"


df["who"] = df.apply(who, axis=1)
cut = lambda s, b, l: pd.cut(s, b, labels=l)  # noqa: E731
df["value_b"] = cut(df["value"], [0, 1e6, 1e7, 1e8, np.inf],
                    ["<10L", "10L-1Cr", "1-10Cr", ">10Cr"])
df["pct_mcap_b"] = cut(df["value_pct_mcap"], [0, 0.01, 0.05, 0.2, np.inf],
                       ["<0.01%", "0.01-0.05%", "0.05-0.2%", ">0.2%"])
df["stake_b"] = cut(df["stake_added_pct"], [-1, 0.005, 0.05, 0.25, np.inf],
                    ["~0", "0-0.05pp", "0.05-0.25pp", ">0.25pp"])
df["mcap_b"] = cut(df["market_cap_cr"], [0, 500, 2000, 10000, 50000, np.inf],
                   ["<500Cr", "500-2kCr", "2k-10kCr", "10k-50kCr", ">50kCr"])
df["prior_b"] = cut(df["ret63"], [-np.inf, -0.3, -0.1, 0.1, 0.3, np.inf],
                    ["<-30%", "-30..-10%", "-10..+10%", "+10..+30%", ">+30%"])
df["below_hi_b"] = cut(df["below_hi"], [-1.01, -0.5, -0.25, -0.1, 0.01],
                       [">50% below", "25-50%", "10-25%", "<10% below"])
df["lag_b"] = cut(df["lag_days"], [-1, 2, 5, 30, np.inf], ["0-2d", "3-5d", "6-30d", ">30d"])
df["people_b"] = cut(df["n_people"], [0, 1, 2, np.inf], ["1", "2", "3+"])
df["liq_b"] = cut(df["median_value"], [0, 1e6, 1e7, 1e8, np.inf],
                  ["<10L/day", "10L-1Cr", "1-10Cr", ">10Cr/day"])
df["first_b"] = df["first_in_year"].map({True: "first in 1y", False: "repeat"})
df["promo_stake_b"] = cut(df["promoter_pre_pct"], [-1, 30, 50, 70, 101],
                          ["<30%", "30-50%", "50-70%", ">70%"])


def table(col):
    rows = []
    for k, g in df.groupby(col, observed=True):
        row = {col: k, "n": len(g)}
        for h in H:
            m = g[[f"{PRE}_{h}", "t0"]].dropna()
            c = clustered_mean(m[f"{PRE}_{h}"].tolist(), m["t0"].tolist())
            row[f"{PRE}{h}"] = f"{c['mean'] * 100:+.2f}% ({c['t']:+.1f})"
        row["cost"] = f"{g['cost'].mean() * 100:.2f}%"
        row["net20"] = f"{g['net_20'].mean() * 100:+.2f}%"
        rows.append(row)
    return pd.DataFrame(rows)


print(f"=== period {period}: {len(df)} buy-days ===")
for col in ["who", "value_b", "pct_mcap_b", "stake_b", "mcap_b", "prior_b", "below_hi_b",
            "lag_b", "people_b", "liq_b", "first_b", "promo_stake_b", "year"]:
    if COLS and col not in COLS:
        continue
    print(table(col).to_string(index=False))
    print()
