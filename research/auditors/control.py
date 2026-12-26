"""Characteristic-matched abnormal returns: each auditor-resignation day against every NSE stock in
the same market-cap band and prior-63-session-return band on the same entry day.

Prices are chained from close/prev_close (NSE adjusts prev_close on ex-dates), so splits and
bonuses do not show up as fake returns. Returns are open(t0) -> open(t0+h).

Usage: python control.py store.duckdb events.parquet out.parquet  (store holds mkt_market_cap)
"""

import sys

import duckdb
import numpy as np
import pandas as pd

store_path, buys_path, out_path = sys.argv[1:4]
H = (1, 5, 20, 60)
CAP_BINS = [0, 500, 2000, 10000, 50000, np.inf]
MOM_BINS = [-np.inf, -0.3, -0.1, 0.1, 0.3, np.inf]

con = duckdb.connect(store_path, read_only=True)
con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
px = con.execute("""
    SELECT isin, trade_date, open, close, prev_close FROM prices_daily
    WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ','SM','ST') AND isin IS NOT NULL
      AND close > 0 AND prev_close > 0 AND open > 0
    QUALIFY row_number() OVER (PARTITION BY isin, trade_date ORDER BY series) = 1
    ORDER BY isin, trade_date
""").df()
con.close()

px["d"] = (px["close"] / px["prev_close"]).clip(0.2, 5.0)
g = px.groupby("isin", sort=False)
px["adj_close"] = g["d"].cumprod()
px["adj_open"] = px["open"] / px["close"] * px["adj_close"]
px["mom"] = px["adj_close"] / g["adj_close"].shift(63) - 1
# features are known at the previous close; entry at today's open
px["mom_prev"] = g["mom"].shift(1)
for h in H:
    px[f"f{h}"] = g["adj_open"].shift(-h) / px["adj_open"] - 1
px = px.drop(columns=["open", "close", "prev_close", "d", "adj_close", "adj_open", "mom"])
px["trade_date"] = pd.to_datetime(px["trade_date"])

mc = duckdb.connect(store_path, read_only=True)
mc.execute("SET memory_limit='1GB'; SET threads=1")
cap = mc.execute("""SELECT isin, trade_date AS cap_day, market_cap_cr FROM mkt_market_cap
                    WHERE isin IS NOT NULL AND market_cap_cr > 0""").df()
mc.close()
cap["cap_day"] = pd.to_datetime(cap["cap_day"]) + pd.Timedelta(days=1)  # known next day
cap = cap.sort_values("cap_day").drop_duplicates(["isin", "cap_day"], keep="last")
px = pd.merge_asof(px.sort_values("trade_date"), cap, left_on="trade_date",
                   right_on="cap_day", by="isin", direction="backward")
px["cap_b"] = pd.cut(px["market_cap_cr"], CAP_BINS, labels=False)
px["mom_b"] = pd.cut(px["mom_prev"], MOM_BINS, labels=False)
cell = px.dropna(subset=["cap_b", "mom_b"])
# winsorise forward returns per day at 1%/99% so a few broken series do not drive the cell mean
ctrl = []
for h in H:
    q = cell.groupby("trade_date")[f"f{h}"].transform(lambda s: s.clip(s.quantile(.01),
                                                                       s.quantile(.99)))
    cell = cell.assign(**{f"w{h}": q})
ctrl = cell.groupby(["trade_date", "cap_b", "mom_b"])[[f"w{h}" for h in H]].mean()
ctrl.columns = [f"c{h}" for h in H]
ctrl = ctrl.reset_index()

buys = pd.read_parquet(buys_path)
buys["t0"] = pd.to_datetime(buys["t0"])
ev = buys.merge(px[["isin", "trade_date", "cap_b", "mom_b"] + [f"f{h}" for h in H]],
                left_on=["isin", "t0"], right_on=["isin", "trade_date"], how="left")
ev = ev.merge(ctrl, on=["trade_date", "cap_b", "mom_b"], how="left")
for h in H:
    ev[f"mar_{h}"] = ev[f"f{h}"] - ev[f"c{h}"]
ev.to_parquet(out_path)
print("events", len(ev), "matched", int(ev["mar_20"].notna().sum()))
