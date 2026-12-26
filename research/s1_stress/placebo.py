"""Placebo for S1: same entry times, random stocks that pass S1's filters but had no insider buy.

For each S1 entry in run `chk`, pick a random NSE stock on the same day with market cap
Rs500-2,000 crore (latest mkt_market_cap shares x close), 60-session median traded value of at
least Rs1 crore, a 63-session return of at least -30%, and no insider open-market buy public in
the previous 90 calendar days. Writes signal runs placebo_<seed> (S1 rows replaced, S2 and
vetoes kept).

Usage: python placebo.py store.duckdb seed [seed ...]
"""

import sys

import duckdb
import numpy as np
import pandas as pd

path, seeds = sys.argv[1], [int(s) for s in sys.argv[2:]]
con = duckdb.connect(path, read_only=True)
con.execute("SET memory_limit='1GB'; SET threads=2")

s1 = con.execute("""SELECT * FROM signals WHERE run_id = 'chk' AND signal_code = 'S1'""").df()
s1["ist"] = pd.to_datetime(s1["as_of"], utc=True).dt.tz_convert("Asia/Kolkata")
# bars are public from 18:00 IST; earlier signals see the previous session
s1["feat_day"] = [(t.normalize() if t.hour >= 18 else t.normalize() - pd.Timedelta(days=1))
                  .tz_localize(None) for t in s1["ist"]]

px = con.execute("""
    SELECT isin, any_value(symbol) AS symbol, trade_date, sum(close * volume) AS value,
           max(close) AS close, max(prev_close) AS prev_close
    FROM prices_daily
    WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ') AND isin IS NOT NULL
      AND close > 0 AND prev_close > 0
    GROUP BY isin, trade_date ORDER BY isin, trade_date
""").df()
px["trade_date"] = pd.to_datetime(px["trade_date"])
g = px.groupby("isin", sort=False)
px["adj"] = (px["close"] / px["prev_close"]).clip(0.2, 5).groupby(px["isin"]).cumprod()
px["ret63"] = px["adj"] / g["adj"].shift(63) - 1
px["mv"] = g["value"].transform(lambda s: s.rolling(60, min_periods=48).median())
px = px.drop(columns=["adj", "prev_close", "value"])

cap = con.execute("""SELECT isin, trade_date AS cap_day, shares FROM mkt_market_cap
                     WHERE isin IS NOT NULL AND shares > 0""").df()
cap["cap_day"] = pd.to_datetime(cap["cap_day"])
cap = cap.sort_values("cap_day").drop_duplicates(["isin", "cap_day"], keep="last")

days = sorted(s1["feat_day"].unique())
# last bar on or before each feature day, per stock
cand = []
for d in days:
    win = px[(px["trade_date"] <= d) & (px["trade_date"] > d - pd.Timedelta(days=10))]
    last = win.sort_values("trade_date").groupby("isin").tail(1)
    last = last[last["trade_date"] >= d - pd.Timedelta(days=5)].assign(feat_day=d)
    cand.append(last)
cand = pd.concat(cand, ignore_index=True)
cand = pd.merge_asof(cand.sort_values("trade_date"), cap, left_on="trade_date",
                     right_on="cap_day", by="isin", direction="backward")
cand["mcap_cr"] = cand["shares"] * cand["close"] / 1e7
cand = cand[cand["mcap_cr"].between(500, 2000) & (cand["mv"] >= 1e7)
            & (cand["ret63"] >= -0.30)]

buys = con.execute("""
    SELECT DISTINCT isin, (first_public_at AT TIME ZONE 'Asia/Kolkata')::DATE AS d
    FROM events WHERE event_type = 'insider_trade' AND payload->>'txn_type' = 'buy'
      AND payload->>'mode' = 'market' AND isin IS NOT NULL""").df()
buys["d"] = pd.to_datetime(buys["d"])
con.close()
recent = cand.merge(buys, on="isin")
recent = recent[(recent["d"] <= recent["feat_day"])
                & (recent["d"] > recent["feat_day"] - pd.Timedelta(days=90))]
bad = set(zip(recent["isin"], recent["feat_day"], strict=True))
cand = cand[[(i, d) not in bad for i, d in zip(cand["isin"], cand["feat_day"], strict=True)]]
pool = {d: grp[["isin", "symbol"]].to_numpy() for d, grp in cand.groupby("feat_day")}
print("feature days", len(days), "with candidates", len(pool),
      "median pool", int(np.median([len(v) for v in pool.values()])))

w = duckdb.connect(path)
w.execute("SET memory_limit='1GB'")
for seed in seeds:
    rng = np.random.default_rng(seed)
    picks = []
    for d in s1["feat_day"]:
        p = pool.get(d)
        picks.append(p[rng.integers(len(p))] if p is not None and len(p) else (None, None))
    name = f"placebo_{seed}"
    fake = s1.drop(columns=["ist", "feat_day"]).copy()
    fake["isin"] = [x[0] for x in picks]
    fake["symbol"] = [x[1] for x in picks]
    fake = fake[fake["isin"].notna()]
    fake["run_id"] = name
    fake["reason"] = "placebo: random stock passing S1 filters, no insider buy"
    fake["event_ids"] = "[]"
    w.execute("DELETE FROM signals WHERE run_id = ?", [name])
    w.register("fake", fake)
    w.execute("INSERT INTO signals BY NAME SELECT * FROM fake")
    w.unregister("fake")
    w.execute("""INSERT INTO signals SELECT * REPLACE (? AS run_id) FROM signals
                 WHERE run_id = 'chk' AND signal_code <> 'S1'""", [name])
    print(name, len(fake), "placebo entries of", len(s1))
w.close()
