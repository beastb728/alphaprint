"""Group SAST acquisition days and print mean returns against matched peers (mar_) and
against all stocks after costs, with date-clustered t in brackets.

Usage: python analyse.py matched.parquet [period] [cols]
period: all | disc (2020-23) | hold (2024+); cols: comma list of groupings to print
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
period = sys.argv[2] if len(sys.argv) > 2 else "all"
COLS = sys.argv[3].split(",") if len(sys.argv) > 3 else None
df["t0"] = pd.to_datetime(df["t0"])
H = (1, 5, 20, 60)
# trim every return at the 1%/99% of all events: a few broken price chains (schemes,
# relistings) give +1,000% "returns" that would otherwise drive group means
for c in [f"mar_{h}" for h in H] + ["ar_60"]:
    df[c] = df[c].clip(df[c].quantile(0.01), df[c].quantile(0.99))
if period == "disc":
    df = df[df["t0"] < "2024-01-01"]
elif period == "hold":
    df = df[df["t0"] >= "2024-01-01"]

cut = lambda s, b, l: pd.cut(s, b, labels=l)


def who(r):
    if r.is_promoter:
        return "promoter (comparison)"
    if r.acq_class == "trustee/lender" or r.mode_class == "pledge/invocation":
        return "trustee/lender/pledge"
    if r.post_pct >= 25:
        return "outside, post >=25% (takeover zone)"
    return "outside investor"


df["who"] = df.apply(who, axis=1)
df["reg"] = np.where(df["crossed5"], "crossed 5%", "added (already >=5%)")
df["change_b"] = cut(df["change_pct"], [-np.inf, 0, 1, 2, 5, np.inf],
                     ["<=0", "0-1pp", "1-2pp", "2-5pp", ">5pp"])
df["post_b"] = cut(df["post_pct"], [-np.inf, 5, 7.5, 10, 15, 25, np.inf],
                   ["<5%", "5-7.5%", "7.5-10%", "10-15%", "15-25%", ">=25%"])
df["mcap_b"] = cut(df["market_cap_cr"], [0, 500, 2000, 10000, 50000, np.inf],
                   ["<500Cr", "500-2kCr", "2k-10kCr", "10k-50kCr", ">50kCr"])
df["prior_b"] = cut(df["ret63"], [-np.inf, -0.3, -0.1, 0.1, 0.3, np.inf],
                    ["<-30%", "-30..-10%", "-10..+10%", "+10..+30%", ">+30%"])
df["lag_b"] = cut(df["lag_days"], [-1, 2, 5, 10, np.inf], ["0-2d", "3-5d", "6-10d", ">10d"])
df["liq_b"] = cut(df["median_value"], [0, 1e6, 1e7, 1e8, np.inf],
                  ["<10L/day", "10L-1Cr", "1-10Cr", ">10Cr/day"])
df["first_b"] = df["first_in_year"].map({True: "first in 1y", False: "repeat"})
df["many_b"] = np.where(df["n_acquirers"] > 1, "2+ acquirers same day", "1 acquirer")


def fmt(g, col):
    m = g[[col, "t0"]].dropna()
    if len(m) < 3:
        return ""
    c = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{c['mean'] * 100:+.2f}% ({c['t']:+.1f})"


def table(d, col):
    rows = []
    for k, g in d.groupby(col, observed=True):
        row = {col: k, "n": len(g)}
        for h in H:
            row[f"peers{h}"] = fmt(g, f"mar_{h}")
        g = g.assign(net60=g["ar_60"] - g["cost"], mnet60=g["mar_60"] - g["cost"])
        row["peers60 med"] = f"{g['mar_60'].median() * 100:+.1f}%"
        row["peers60 net"] = fmt(g, "mnet60")
        row["all60 net"] = fmt(g, "net60")
        row["cost"] = f"{g['cost'].mean() * 100:.2f}%"
        rows.append(row)
    return pd.DataFrame(rows)


pd.set_option("display.width", 250)
print(f"=== period {period}: {len(df)} acquisition days ===")
print(table(df, "who").to_string(index=False), "\n")
out = df[df["who"] == "outside investor"]
print(f"--- outside investors only (no trustees/pledges, post <25%): {len(out)} ---\n")
for col in ["acq_class", "reg", "change_b", "post_b", "mode_class", "mcap_b", "prior_b",
            "lag_b", "liq_b", "first_b", "many_b", "year"]:
    if COLS and col not in COLS:
        continue
    print(table(out, col).to_string(index=False), "\n")
