"""Does the last results reaction change what an S1-type insider buy earns?

Insider open-market buy days (same grouping as research/insider_buys/build.py), entry at the
next open after disclosure, kept to rule C of reports/Which insider buys work.md (company
Rs 500-2,000 Cr, trades >= Rs 1 Cr a day, no fall > 30% over 63 sessions). Each buy is tagged
with the stock's latest results release whose EAR window closed before the entry open, if
that release was within the previous 63 sessions.

Usage: python s1_overlay.py <store.duckdb> <events.parquet from build.py> <out.parquet>
"""

import sys

import duckdb
import numpy as np
import pandas as pd

import panel
from alphaprint.backtest.event_study import clustered_mean

store_path, rel_path, out_path = sys.argv[1:4]
H = (20, 60)

SQL = """
WITH raw AS (
  SELECT isin, first_public_at,
         (first_public_at AT TIME ZONE 'Asia/Kolkata')::DATE AS pub_day,
         lower(payload->>'person_name') AS person,
         TRY_CAST(payload->>'quantity' AS DOUBLE) AS qty,
         payload->>'txn_from' AS txn_from, payload->>'txn_to' AS txn_to
  FROM events
  WHERE event_type = 'insider_trade' AND payload->>'txn_type' = 'buy'
    AND payload->>'mode' = 'market' AND isin IS NOT NULL
),
dedup AS (
  SELECT * FROM raw
  QUALIFY row_number() OVER (PARTITION BY isin, person, qty, txn_from, txn_to
                             ORDER BY first_public_at) = 1
)
SELECT isin, pub_day, min(first_public_at) AT TIME ZONE 'Asia/Kolkata' AS ts_ist
FROM dedup GROUP BY isin, pub_day
"""

con = duckdb.connect(store_path, read_only=True)
con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
buys = con.execute(SQL).df()
P = panel.load(con)
con.close()
fw = panel.forward(P, 0, H)

buys = buys[buys["isin"].isin(P.isins)].copy()
ts = pd.to_datetime(buys["ts_ist"])
day = ts.dt.normalize()
pos = P.cal.searchsorted(day)
on_day = (pos < P.T) & (P.cal[np.minimum(pos, P.T - 1)] == day)
pre_open = (ts.dt.hour * 60 + ts.dt.minute) < 9 * 60 + 15
buys["te"] = np.where(on_day & pre_open, pos, pos + 1)  # next open after disclosure
buys = buys[buys["te"] < P.T].reset_index(drop=True)
t, j = buys["te"].to_numpy(), P.isins.get_indexer(buys["isin"])
c = P.cell[t, j]
cc = np.where(c >= 0, c, 0)
buys["entry_date"] = P.cal[t]
buys["market_cap_cr"] = P.cap_prev[t, j]
buys["ret63"] = P.mom_prev[t, j]
buys["median_value"] = panel.median_value(P, t, j)
buys["cost"] = panel.round_trip_cost(buys["median_value"])
buys["entered"] = np.isfinite(P.O[t, j])
for h in H:
    f, fcell, fmkt = fw[h]
    buys[f"ar_{h}"] = f[t, j] - fmkt[t]
    buys[f"mar_{h}"] = np.where(c >= 0, f[t, j] - fcell[t, cc], np.nan)

# latest results release whose EAR window (close d0+1) ended before the entry open
rel = pd.read_parquet(rel_path)
rel = rel[rel["ear"].notna()].copy()
rel["known_row"] = P.cal.get_indexer(pd.to_datetime(rel["d0_date"])) + 1  # close of d0+1
rel = rel[["isin", "known_row", "ear", "abn_vol"]].sort_values("known_row")
buys["key"] = buys["te"] - 1  # need known_row <= te - 1
buys = pd.merge_asof(buys.sort_values("key"), rel.rename(columns={"known_row": "rel_row"}),
                     left_on="key", right_on="rel_row", by="isin", direction="backward")
buys["sessions_since"] = buys["key"] - buys["rel_row"]
recent = buys["sessions_since"] <= 63
buys.loc[~recent, ["ear", "abn_vol"]] = np.nan
buys.to_parquet(out_path)

d = buys[buys["entered"] & buys["mar_20"].notna()].copy()
d["t0"] = d["entry_date"]
for col in ["mar_20", "mar_60", "ar_60"]:
    d[col] = d[col].clip(d[col].quantile(0.01), d[col].quantile(0.99))
d = d[d["market_cap_cr"].between(500, 2000) & (d["median_value"] >= 1e7)
      & ~(d["ret63"] < -0.3)]
d["ear_b"] = pd.cut(d["ear"], [-np.inf, -0.05, 0.05, np.inf],
                    labels=["EAR <= -5%", "-5%..+5%", "EAR >= +5%"]).cat.add_categories(
    "no release in 63 sessions").fillna("no release in 63 sessions")


def fmt(g, col):
    m = g[[col, "t0"]].dropna()
    if len(m) < 10:
        return ""
    r = clustered_mean(m[col].tolist(), m["t0"].tolist())
    return f"{r['mean'] * 100:+.2f}% ({r['t']:+.1f})"


rows = []
for per, pm in (("2020-23", d["t0"] < "2024"), ("2024-26", d["t0"] >= "2024")):
    g0 = d[pm]
    for name, g in [("all rule-C buys", g0)] + list(g0.groupby("ear_b", observed=True)):
        g = g.assign(mnet=g["mar_60"] - g["cost"], net=g["ar_60"] - g["cost"])
        rows.append({"period": per, "group": name, "n": len(g),
                     "vs peers 20d": fmt(g, "mar_20"), "vs peers 60d": fmt(g, "mar_60"),
                     "vs peers 60d net": fmt(g, "mnet"),
                     "vs all stocks 60d net": fmt(g, "net"),
                     "cost": f"{g['cost'].mean() * 100:.2f}%"})
pd.set_option("display.width", 250)
print(pd.DataFrame(rows).to_string(index=False))
