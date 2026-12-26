"""Candidate results-drift rules, thresholds fixed from 2020-23 (analyse.py disc: EAR deciles
end near -7% and +7%), scored on both periods against matched peers and against all stocks
after costs. Long rules want positive numbers; avoid rules want negative ones.

Usage: python rule.py events.parquet
"""

import sys

import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
df = df[df["entered"] & df["ear"].notna() & df["mar_5"].notna()].copy()
df["t0"] = pd.to_datetime(df["entry_date"])
for c in ["mar_20", "mar_40", "mar_60", "ar_60"]:  # same 1%/99% trim as analyse.py
    df[c] = df[c].clip(df[c].quantile(0.01), df[c].quantile(0.99))

liquid = df.median_value >= 1e7
mid = df.market_cap_cr.between(500, 10000)
up, down = df.ear >= 0.07, df.ear <= -0.07
loud = df.abn_vol >= 3
rules = {
    "all releases (comparison)": pd.Series(True, index=df.index),
    "flat reaction, EAR -2..+2% (comparison)": df.ear.abs() <= 0.02,
    "L1: EAR >= +7%, trades >= 1Cr/day": up & liquid,
    "L2: L1 + volume >= 3x": up & liquid & loud,
    "L3: L1 + company 500-10kCr": up & liquid & mid,
    "V1 (avoid): EAR <= -7%": down,
    "V2 (avoid): EAR <= -7%, trades >= 1Cr/day": down & liquid,
    "V3 (avoid): EAR <= -5%, volume >= 3x": (df.ear <= -0.05) & loud,
}


def fmt(g, col):
    m = g[[col, "t0"]].dropna()
    if len(m) < 10:
        return ""
    c = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{c['mean'] * 100:+.2f}% ({c['t']:+.1f})"


rows = []
# 2020 loses Q1 (no 63-session history before April 2020): 2020-23 spans about 45 months
for name, mask in rules.items():
    for per, pm, months in (("2020-23", df.t0 < "2024", 45), ("2024-26", df.t0 >= "2024", 36)):
        g = df[mask & pm]
        g = g.assign(rawnet_60=g.ar_60 - g.cost, mnet_60=g.mar_60 - g.cost)
        rows.append({
            "rule": name, "period": per, "n": len(g),
            "per_year": round(len(g) / months * 12),
            "vs peers 20d": fmt(g, "mar_20"),
            "vs peers 40d": fmt(g, "mar_40"),
            "vs peers 60d": fmt(g, "mar_60"),
            "vs peers 60d net": fmt(g, "mnet_60"),
            "vs all stocks 60d net": fmt(g, "rawnet_60"),
            "cost": f"{g.cost.mean() * 100:.2f}%",
        })
pd.set_option("display.width", 250)
print(pd.DataFrame(rows).to_string(index=False))
