"""Candidate outside-stake rules, picked from 2020-23 cuts (analyse.py disc), scored on both
periods against matched peers and against all stocks after costs.

Usage: python rule.py matched.parquet
"""

import sys

import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

df = pd.read_parquet(sys.argv[1])
df["t0"] = pd.to_datetime(df["t0"])
for c in ["mar_20", "mar_60", "ar_60"]:  # same 1%/99% trim as analyse.py
    df[c] = df[c].clip(df[c].quantile(0.01), df[c].quantile(0.99))

outside = (~df.is_promoter & (df.acq_class != "trustee/lender")
           & (df.mode_class != "pledge/invocation") & (df.post_pct < 25))
fell = df.ret63 <= -0.10
liquid = df.median_value >= 1e7
rules = {
    "promoter acquisitions (comparison)": df.is_promoter,
    "all outside investors": outside,
    "outside, crossed 5%, market buy": outside & df.crossed5 & (df.mode_class == "market"),
    "A: known investor": outside & (df.acq_class == "known investor"),
    "B: outside after a 10%+ fall": outside & fell,
    "C: B + trades >=1Cr/day": outside & fell & liquid,
    "D: B + single acquirer": outside & fell & (df.n_acquirers == 1),
    "E: known investor or corporate, market": outside
    & df.acq_class.isin(["known investor", "corporate"]) & (df.mode_class == "market"),
}


def fmt(g, col):
    m = g[[col, "t0"]].dropna()
    if len(m) < 3:
        return ""
    c = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{c['mean'] * 100:+.2f}% ({c['t']:+.1f})"


rows = []
for name, mask in rules.items():
    for per, pm, months in (("2020-23", df.t0 < "2024", 48), ("2024-26", df.t0 >= "2024", 36)):
        g = df[mask & pm]
        g = g.assign(rawnet_60=g.ar_60 - g.cost, mnet_60=g.mar_60 - g.cost)
        rows.append({
            "rule": name, "period": per, "n": len(g),
            "per_year": round(len(g) / months * 12),
            "vs peers 20d": fmt(g, "mar_20"),
            "vs peers 60d": fmt(g, "mar_60"),
            "vs peers 60d net": fmt(g, "mnet_60"),
            "vs all stocks 60d net": fmt(g, "rawnet_60"),
            "cost": f"{g.cost.mean() * 100:.2f}%",
        })
pd.set_option("display.width", 250)
print(pd.DataFrame(rows).to_string(index=False))
