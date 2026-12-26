"""Every insider open-market buy disclosure -> one row per (stock, IST disclosure day) with
features, then abnormal returns from the next open via the backtest event-study engine.

Usage: python build.py <store.duckdb> <market.duckdb> <out.parquet>
"""

import sys
from datetime import timedelta

import duckdb
import pandas as pd

from alphaprint.backtest.event_study import event_study
from alphaprint.core.store import Store

store_path, market_path, out_path = sys.argv[1:4]

SQL = """
WITH raw AS (
  SELECT isin, symbol, first_public_at,
         (first_public_at AT TIME ZONE 'Asia/Kolkata')::DATE AS pub_day,
         payload->>'person_category' AS cat,
         lower(payload->>'person_name') AS person,
         TRY_CAST(payload->>'value_inr' AS DOUBLE) AS value,
         TRY_CAST(payload->>'quantity' AS DOUBLE) AS qty,
         TRY_CAST(payload->>'pre_pct' AS DOUBLE) AS pre_pct,
         TRY_CAST(payload->>'post_pct' AS DOUBLE) AS post_pct,
         TRY_CAST(payload->>'txn_to' AS DATE) AS txn_to,
         payload->>'txn_from' AS txn_from
  FROM events
  WHERE event_type = 'insider_trade' AND payload->>'txn_type' = 'buy'
    AND payload->>'mode' = 'market' AND isin IS NOT NULL
),
dedup AS (  -- same person, quantity and dates filed twice (NSE + revision) counts once
  SELECT * FROM raw
  QUALIFY row_number() OVER (PARTITION BY isin, person, qty, txn_from, txn_to
                             ORDER BY first_public_at) = 1
)
SELECT isin, any_value(symbol) AS symbol, pub_day, min(first_public_at) AS ts,
       sum(value) AS value, count(DISTINCT person) AS n_people,
       bool_or(cat IN ('promoter', 'promoter_group')) AS has_promoter,
       bool_or(cat IN ('director', 'kmp')) AS has_director_kmp,
       bool_or(cat NOT IN ('promoter', 'promoter_group', 'director', 'kmp')) AS has_other,
       sum(greatest(post_pct - pre_pct, 0)) FILTER (WHERE post_pct < 100 AND pre_pct >= 0)
           AS stake_added_pct,
       max(pre_pct) FILTER (WHERE cat IN ('promoter', 'promoter_group')) AS promoter_pre_pct,
       median(date_diff('day', txn_to, pub_day)) AS lag_days
FROM dedup GROUP BY isin, pub_day
"""

with Store(store_path, read_only=True) as st:
    st.con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
    ev = st.con.execute(SQL).df()
    print("buy days", len(ev))

    # first buy in 365 days, and other buy-days in the trailing 30 days (cluster)
    ev = ev.sort_values(["isin", "pub_day"]).reset_index(drop=True)
    prev = ev.groupby("isin")["pub_day"].shift()
    ev["days_since_prev"] = (pd.to_datetime(ev["pub_day"]) - pd.to_datetime(prev)).dt.days
    ev["first_in_year"] = ev["days_since_prev"].isna() | (ev["days_since_prev"] > 365)

    res = event_study(st, ev.assign(event_id=[f"b{i}" for i in range(len(ev))]),
                      horizons=(1, 5, 10, 20, 40, 60), ts_col="ts")
    table = res.events
    print("measured", len(table), "dropped", len(res.dropped))

    # prior 63-session return and distance below the 252-session high, from raw closes
    # (small split errors only blur the bucket a stock falls in)
    px = st.con.execute("""
        SELECT isin, trade_date, close FROM prices_daily
        WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ','SM','ST') AND isin IS NOT NULL
        QUALIFY row_number() OVER (PARTITION BY isin, trade_date ORDER BY series) = 1
    """).df()

px = px.sort_values(["isin", "trade_date"])
g = px.groupby("isin")["close"]
px["ret63"] = g.pct_change(63, fill_method=None)
px["hi252"] = g.transform(lambda s: s.rolling(252, min_periods=60).max())
px["below_hi"] = px["close"] / px["hi252"] - 1
px["trade_date"] = pd.to_datetime(px["trade_date"])

table = table.merge(ev.drop(columns=["symbol", "ts", "isin"]).assign(
    event_id=[f"b{i}" for i in range(len(ev))]), on="event_id", how="left")
# features as of the last close before the entry day t0
table["t0"] = pd.to_datetime(table["t0"])
look = px[["isin", "trade_date", "close", "ret63", "below_hi"]].rename(
    columns={"trade_date": "asof_day"})
table = table.sort_values("t0")
table["asof_key"] = table["t0"] - timedelta(days=1)
table = pd.merge_asof(table, look.sort_values("asof_day"), left_on="asof_key",
                      right_on="asof_day", by="isin", direction="backward")

# market cap (crore) from the latest month sample before t0
mc = duckdb.connect(market_path, read_only=True)
mc.execute("SET memory_limit='1GB'; SET threads=2")
cap = mc.execute("""SELECT isin, trade_date AS cap_day, market_cap_cr FROM mkt_market_cap
                    WHERE isin IS NOT NULL AND market_cap_cr > 0""").df()
cap["cap_day"] = pd.to_datetime(cap["cap_day"])
cap = cap.sort_values("cap_day").drop_duplicates(["isin", "cap_day"])
table = pd.merge_asof(table.sort_values("asof_key"), cap, left_on="asof_key",
                      right_on="cap_day", by="isin", direction="backward")
table["value_pct_mcap"] = table["value"] / (table["market_cap_cr"] * 1e7) * 100
table["year"] = table["t0"].dt.year
for h in (1, 5, 10, 20, 40, 60):
    table[f"net_{h}"] = table[f"ar_{h}"] - table["cost"]
table.to_parquet(out_path)
print("saved", out_path, len(table), "rows;",
      "mcap known", round(table["market_cap_cr"].notna().mean() * 100), "%")
