"""Insider track records: every insider open-market buy, its own result, and the buyer's
record from earlier buys whose result was already known at the time.

One row per (stock, insider, IST disclosure day). Entry is the open of the first session that
starts after the filing was public (09:15 IST). Returns run open(t0) -> open(t0+h) on a price
chain built from close/prev_close (split- and bonus-safe), and are compared with every NSE stock
in the same market-cap band x prior-63-session-return band on the same day (`mar_h`).

Track record of a buy at day d by insider p in company c (point in time):
  earlier buys by p in c with entry + 60 sessions on or before d (their 60-day result known),
  counted once per disclosure day. Also the same for p in any company (name match), and for
  all insiders of c ("company record").

Usage: python build.py <store.duckdb> <out.parquet>
"""

import sys

import duckdb
import numpy as np
import pandas as pd

store_path, out_path = sys.argv[1:3]
H = (5, 20, 60)
CAP_BINS = [0, 500, 2000, 10000, 50000, np.inf]
MOM_BINS = [-np.inf, -0.3, -0.1, 0.1, 0.3, np.inf]

con = duckdb.connect(store_path, read_only=True)
con.execute("SET memory_limit='1500MB'; SET threads=2; SET preserve_insertion_order=false")

buys = con.execute("""
WITH raw AS (
  SELECT isin, symbol, first_public_at,
         (first_public_at AT TIME ZONE 'Asia/Kolkata') AS ts_ist,
         payload->>'person_category' AS cat,
         trim(regexp_replace(lower(payload->>'person_name'),
              '\\b(mr|mrs|ms|shri|smt|dr|late)\\b\\.?|[^a-z ]', ' ', 'g')) AS person,
         TRY_CAST(payload->>'value_inr' AS DOUBLE) AS value,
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
SELECT isin, any_value(symbol) AS symbol, regexp_replace(person, ' +', ' ', 'g') AS person,
       ts_ist::DATE AS pub_day, min(ts_ist) AS ts_ist, any_value(cat) AS cat,
       sum(value) AS value
FROM dedup WHERE person <> '' GROUP BY isin, person, pub_day
""").df()
print("person buy-days", len(buys))

px = con.execute("""
    SELECT isin, trade_date, open, close, prev_close, close * volume AS traded FROM prices_daily
    WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ','SM','ST') AND isin IS NOT NULL
      AND close > 0 AND prev_close > 0 AND open > 0
    QUALIFY row_number() OVER (PARTITION BY isin, trade_date ORDER BY series) = 1
    ORDER BY isin, trade_date
""").df()
cap = con.execute("""SELECT isin, trade_date AS cap_day, market_cap_cr FROM mkt_market_cap
                     WHERE isin IS NOT NULL AND market_cap_cr > 0""").df()
con.close()

# --- price panel: chained prices, prior momentum, liquidity, forward open-to-open returns ---
px["d"] = (px["close"] / px["prev_close"]).clip(0.2, 5.0)
g = px.groupby("isin", sort=False)
px["adj_close"] = g["d"].cumprod()
px["adj_open"] = px["open"] / px["close"] * px["adj_close"]
px["mom_prev"] = (px["adj_close"] / g["adj_close"].shift(63) - 1).groupby(px["isin"]).shift(1)
px["medval_prev"] = g["traded"].transform(
    lambda s: s.rolling(60, min_periods=20).median().shift(1))
px["i"] = g.cumcount()
for h in H:
    px[f"f{h}"] = g["adj_open"].shift(-h) / px["adj_open"] - 1
px["known_day"] = g["trade_date"].shift(-60)  # the 60-day result is known after this open
px = px.drop(columns=["open", "close", "prev_close", "d", "adj_close", "adj_open", "traded"])
px["trade_date"] = pd.to_datetime(px["trade_date"])
px["known_day"] = pd.to_datetime(px["known_day"])

cap["cap_day"] = pd.to_datetime(cap["cap_day"]) + pd.Timedelta(days=1)  # known next day
cap = cap.sort_values("cap_day").drop_duplicates(["isin", "cap_day"], keep="last")
px = pd.merge_asof(px.sort_values("trade_date"), cap, left_on="trade_date",
                   right_on="cap_day", by="isin", direction="backward").drop(columns="cap_day")
px["cap_b"] = pd.cut(px["market_cap_cr"], CAP_BINS, labels=False)
px["mom_b"] = pd.cut(px["mom_prev"], MOM_BINS, labels=False)

cell = px.dropna(subset=["cap_b", "mom_b"])
for h in H:  # winsorise per day so a few broken series don't drive a cell
    cell[f"w{h}"] = cell.groupby("trade_date")[f"f{h}"].transform(
        lambda s: s.clip(s.quantile(.01), s.quantile(.99)))
ctrl = cell.groupby(["trade_date", "cap_b", "mom_b"])[[f"w{h}" for h in H]].mean()
ctrl.columns = [f"c{h}" for h in H]
ctrl = ctrl.reset_index()
del cell

# --- entry day: first session whose open (09:15 IST) is after the filing was public ---
b = buys.copy()
b["ts_ist"] = pd.to_datetime(b["ts_ist"]).dt.tz_localize(None)
b["earliest"] = b["ts_ist"].dt.normalize() + pd.to_timedelta(
    np.where(b["ts_ist"].dt.time < pd.Timestamp("09:15").time(), 0, 1), unit="D")
b = pd.merge_asof(b.sort_values("earliest"),
                  px.sort_values("trade_date").rename(columns={"trade_date": "t0"}),
                  left_on="earliest", right_on="t0", by="isin", direction="forward",
                  tolerance=pd.Timedelta(days=10))
b = b.merge(ctrl, left_on=["t0", "cap_b", "mom_b"], right_on=["trade_date", "cap_b", "mom_b"],
            how="left").drop(columns="trade_date")
for h in H:
    b[f"mar_{h}"] = b[f"f{h}"] - b[f"c{h}"]
lo, hi = b["mar_60"].quantile([0.01, 0.99])
b["mar_60_w"] = b["mar_60"].clip(lo, hi)
b["pub_day"] = pd.to_datetime(b["pub_day"])
print("entered", int(b["t0"].notna().sum()), "with 60-day result", int(b["mar_60"].notna().sum()))

# --- point-in-time track records via a self-join in DuckDB ---
q = duckdb.connect()
q.execute("SET memory_limit='1GB'; SET threads=2")
q.register("b", b[["isin", "person", "pub_day", "known_day", "mar_60_w"]].assign(
    rid=np.arange(len(b))))


def record(keys: list[str], tag: str) -> pd.DataFrame:
    on = " AND ".join(f"p.{k} = c.{k}" for k in keys)
    return q.execute(f"""
        SELECT c.rid, count(p.mar_60_w) AS {tag}_n, avg(p.mar_60_w) AS {tag}_mean,
               avg((p.mar_60_w > 0)::INT) AS {tag}_hit
        FROM b c JOIN b p ON {on} AND p.pub_day < c.pub_day AND p.known_day <= c.pub_day
                          AND p.mar_60_w IS NOT NULL
        GROUP BY c.rid""").df()


b["rid"] = np.arange(len(b))
for keys, tag in ((["isin", "person"], "pc"), (["person"], "p"), (["isin"], "co")):
    b = b.merge(record(keys, tag), on="rid", how="left")
    b[f"{tag}_n"] = b[f"{tag}_n"].fillna(0).astype(int)

b["year"] = b["t0"].dt.year
b.drop(columns=["rid", "earliest"]).to_parquet(out_path)
print("saved", out_path, len(b))
print("with own record in company (pc_n>=1):", int((b.pc_n >= 1).sum()),
      " >=2:", int((b.pc_n >= 2).sum()), " >=3:", int((b.pc_n >= 3).sum()))
