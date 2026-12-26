"""Sort results releases by earnings announcement return (EAR) and print drift from the entry
open (after the EAR window) against matched peers (mar_) and against all stocks after costs,
with date-clustered t in brackets.

Usage: python analyse.py events.parquet [period] [sections]
period: all | disc (2020-23) | hold (2024+); sections: comma list of table names to print
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
period = sys.argv[2] if len(sys.argv) > 2 else "all"
SECTIONS = sys.argv[3].split(",") if len(sys.argv) > 3 else None
H = (5, 20, 40, 60)
df = df[df["entered"] & df["ear"].notna() & df["mar_5"].notna()].copy()
df["t0"] = pd.to_datetime(df["entry_date"])
# trim every return at the 1%/99% of all releases (broken price chains, schemes)
for c in [f"mar_{h}" for h in H] + [f"ar_{h}" for h in H]:
    df[c] = df[c].clip(df[c].quantile(0.01), df[c].quantile(0.99))
# EAR deciles and quintiles within each calendar quarter of the reaction day
rk = df.groupby("quarter")["ear"].rank(pct=True)
df["ear_dec"] = np.ceil(rk * 10).clip(1, 10).astype(int)
df["ear_q"] = np.ceil(rk * 5).clip(1, 5).astype(int)
if period == "disc":
    df = df[df["t0"] < "2024-01-01"]
elif period == "hold":
    df = df[df["t0"] >= "2024-01-01"]

cut = pd.cut
df["mcap_b"] = cut(df["market_cap_cr"], [0, 500, 2000, 10000, 50000, np.inf],
                   labels=["<500Cr", "500-2kCr", "2k-10kCr", "10k-50kCr", ">50kCr"])
df["liq_b"] = cut(df["median_value"], [0, 1e6, 1e7, 1e8, np.inf],
                  labels=["<10L/day", "10L-1Cr", "1-10Cr", ">10Cr/day"])
df["liquid"] = df["median_value"] >= 1e7
df["vol_b"] = cut(df["abn_vol"], [0, 1.5, 3, np.inf], labels=["vol<1.5x", "1.5-3x", ">=3x"])
df["ear_b"] = cut(df["ear"], [-np.inf, -0.10, -0.05, -0.02, 0.02, 0.05, 0.10, np.inf],
                  labels=["<-10%", "-10..-5%", "-5..-2%", "-2..+2%", "+2..+5%", "+5..+10%",
                          ">+10%"])
df["prior_b"] = cut(df["ret63"], [-np.inf, -0.1, 0.1, np.inf],
                    labels=["fell>10%", "flat", "rose>10%"])


def fmt(g, col):
    m = g[[col, "t0"]].dropna()
    if len(m) < 10:
        return ""
    c = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{c['mean'] * 100:+.2f}% ({c['t']:+.1f})"


def table(d, col):
    rows = []
    for k, g in d.groupby(col, observed=True):
        g = g.assign(mnet60=g["mar_60"] - g["cost"], net60=g["ar_60"] - g["cost"])
        row = {col: k, "n": len(g), "EAR": f"{g['ear'].mean() * 100:+.1f}%"}
        for h in H:
            row[f"peers{h}"] = fmt(g, f"mar_{h}")
        row["peers60 med"] = f"{g['mar_60'].median() * 100:+.1f}%"
        row["peers60 net"] = fmt(g, "mnet60")
        row["all60 net"] = fmt(g, "net60")
        row["cost"] = f"{g['cost'].mean() * 100:.2f}%"
        rows.append(row)
    return pd.DataFrame(rows)


def spread(d, hi, lo, col="ear_dec"):
    """Long top bucket, short bottom bucket: pooled signed returns, date-clustered."""
    s = d[d[col].isin([hi, lo])].copy()
    sign = np.where(s[col] == hi, 1.0, -1.0)
    out = {}
    for h in H:
        s["x"] = s[f"mar_{h}"] * sign
        out[f"peers{h}"] = fmt(s, "x")
    return out


def show(name, frame):
    if SECTIONS and name not in SECTIONS:
        return
    print(f"--- {name} ---")
    print(frame.to_string(index=False), "\n")


pd.set_option("display.width", 250)
print(f"=== period {period}: {len(df)} releases with EAR and entry ===")
show("deciles", table(df, "ear_dec"))
if not SECTIONS or "spread" in SECTIONS:
    print("D10 - D1 spread:", spread(df, 10, 1))
    print("liquid D10 - D1:", spread(df[df["liquid"]], 10, 1))
    print("Q5 - Q1:", spread(df, 5, 1, "ear_q"), "\n")
show("ear_b", table(df, "ear_b"))
show("liquid_deciles", table(df[df["liquid"]], "ear_dec"))
for b in ["<500Cr", "500-2kCr", "2k-10kCr", "10k-50kCr", ">50kCr"]:
    show(f"cap {b}", table(df[df["mcap_b"] == b], "ear_q"))
for b in ["<10L/day", "10L-1Cr", "1-10Cr", ">10Cr/day"]:
    show(f"liq {b}", table(df[df["liq_b"] == b], "ear_q"))
for q, nm in ((5, "top"), (1, "bottom")):
    d = df[df["ear_q"] == q]
    show(f"{nm} quintile by abnormal volume", table(d, "vol_b"))
    show(f"{nm} quintile by prior return", table(d, "prior_b"))
    show(f"{nm} quintile by year", table(d, "year"))
show("all by volume", table(df, "vol_b"))
