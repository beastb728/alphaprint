# Run: python research/insider_buys/rule.py matched.parquet  (see the report in reports/)
import sys

import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
df["t0"] = pd.to_datetime(df["t0"])
rules = {
    "all insider buys": pd.Series(True, index=df.index),
    "current S1-like (fall>=5%, >=10L)": (df.ret63 <= -0.05) & (df.value >= 1e6),
    "A: 500-2kCr": df.market_cap_cr.between(500, 2000),
    "B: A + liq>=1Cr/day": df.market_cap_cr.between(500, 2000) & (df.median_value >= 1e7),
    "C: B + no fall>30%": df.market_cap_cr.between(500, 2000)
    & (df.median_value >= 1e7)
    & ~(df.ret63 < -0.3),
    "D: C + value>=10L": df.market_cap_cr.between(500, 2000)
    & (df.median_value >= 1e7)
    & ~(df.ret63 < -0.3)
    & (df.value >= 1e6),
    "E: 500-10kCr, liq>=1Cr, no fall>30%, >=10L": df.market_cap_cr.between(500, 10000)
    & (df.median_value >= 1e7)
    & ~(df.ret63 < -0.3)
    & (df.value >= 1e6),
}


def fmt(g, col):
    m = g[[col, "t0"]].dropna()
    c = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{c['mean'] * 100:+.2f}% ({c['t']:+.1f})"


rows = []
for name, mask in rules.items():
    for per, pm in (("2020-23", df.t0 < "2024"), ("2024-26", df.t0 >= "2024")):
        g = df[mask & pm]
        g = g.assign(
            rawnet_60=g.ar_60 - g.cost, rawnet_20=g.ar_20 - g.cost, mnet_60=g.mar_60 - g.cost
        )
        rows.append(
            {
                "rule": name,
                "period": per,
                "n": len(g),
                "per_month": round(len(g) / (48 if per == "2020-23" else 36), 1),
                "vs peers 20d": fmt(g, "mar_20"),
                "vs peers 60d": fmt(g, "mar_60"),
                "vs peers 60d net": fmt(g, "mnet_60"),
                "vs all stocks 60d net": fmt(g, "rawnet_60"),
                "cost": f"{g.cost.mean() * 100:.2f}%",
            }
        )
pd.set_option("display.width", 250)
print(pd.DataFrame(rows).to_string(index=False))
