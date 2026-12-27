"""Rare-buy and cluster features for each insider buy, point in time, and their 60-session
returns against matched peers. Lookback features need a year of history, so only buys from
2021 on are used.

  gap_person   days since this insider's previous buy in this company (any, result known or not)
  gap_company  days since any insider's previous buy-day in this company
  n_30d        distinct insiders buying this company in the 30 days up to this disclosure

Usage: python rare.py buys.parquet
"""

import sys

import numpy as np
import pandas as pd

from alphaprint.backtest.event_study import clustered_mean

b = pd.read_parquet(sys.argv[1]).sort_values(["isin", "pub_day"])
b["prev_p"] = b.groupby(["isin", "person"])["pub_day"].shift()
b["gap_person"] = (b["pub_day"] - b["prev_p"]).dt.days
days = b[["isin", "pub_day"]].drop_duplicates().sort_values(["isin", "pub_day"])
days["prev_c"] = days.groupby("isin")["pub_day"].shift()
b = b.merge(days, on=["isin", "pub_day"])
b["gap_company"] = (b["pub_day"] - b["prev_c"]).dt.days
# distinct insiders in the trailing 30 days (inclusive of today)
pairs = b[["isin", "pub_day", "person"]]
m = pairs.merge(pairs, on="isin", suffixes=("", "_o"))
m = m[(m.pub_day_o <= m.pub_day) & (m.pub_day_o > m.pub_day - pd.Timedelta(days=30))]
n30 = m.groupby(["isin", "pub_day"])["person_o"].nunique().rename("n_30d").reset_index()
b = b.merge(n30, on=["isin", "pub_day"], how="left")
b.to_parquet(sys.argv[1].replace(".parquet", "_rare.parquet"))

d = b[b["mar_60"].notna() & (b["t0"] >= "2021-01-01")].copy()
d["period"] = np.where(d["t0"] < "2024-01-01", "2021-23", "2024-26")
s1 = d.market_cap_cr.between(500, 2000) & (d.medval_prev >= 1e7) & ~(d.mom_prev < -0.3)

d["person_gap"] = pd.cut(d["gap_person"].fillna(9999), [-1, 30, 90, 365, 99999],
                         labels=["repeat <=30d", "31-90d", "91-365d", "first in a year+"])
d["company_gap"] = pd.cut(d["gap_company"].fillna(9999), [-1, 30, 90, 365, 99999],
                          labels=["active <=30d", "31-90d", "91-365d", "quiet a year+"])
d["cluster"] = pd.cut(d["n_30d"], [0, 1, 2, 99], labels=["1 insider", "2", "3+"])


def show(dd, col, title):
    print(f"\n### {title}")
    rows = []
    for (per, k), g in dd.groupby(["period", col], observed=True):
        c20 = clustered_mean(g["mar_20"].clip(-1, 3), g["t0"])
        c60 = clustered_mean(g["mar_60"].clip(-1, 3), g["t0"])
        rows.append({"period": per, col: k, "n": len(g), "days": g.t0.nunique(),
                     "+20d": f"{c20['mean'] * 100:+.1f}% ({c20['t']:+.1f})",
                     "+60d": f"{c60['mean'] * 100:+.1f}% ({c60['t']:+.1f})",
                     "hit60": f"{(g.mar_60 > 0).mean() * 100:.0f}%"})
    print(pd.DataFrame(rows).to_string(index=False))


for col, label in (("person_gap", "this insider's previous buy here"),
                   ("company_gap", "any insider's previous buy here"),
                   ("cluster", "insiders buying in the last 30 days")):
    show(d, col, f"{label} | ALL")
    show(d[s1], col, f"{label} | S1 rule C universe")
