"""Characteristic-matched abnormal returns for buyback and open-offer events.

Peers: every NSE stock in the same market-cap band x prior-63-session-return band on the
event's entry day t0 (as research/outside_stakes/control.py). Peer returns are winsorised at
1%/99% across the cell, then averaged. Prices are chained from close/prev_close (NSE adjusts
prev_close on ex-dates); note this also strips the buyback ex-date "adjustment", if any.

Windows (event return minus peer-cell return over the same window):
  mar_h     open(t0) -> open(t0+h), h = 1, 5, 20, 60      tradable from the next open
  mgap      close(pre) -> open(t0)  pre = last close before the news was public; the move
            the next-open buyer cannot get
  mrun20    close(pre-20) -> close(pre)                    run-up before the news
  mwin_na   bb_notice only: open(t0) -> close before the approval was public (pre-approval drift)
  mcap_ex   tender only: open(t0) -> open(ex-date), ex-date = record date (T+1 settlement)
  mcap_ex20 tender only: open(t0) -> open(ex-date + 20)    holding through the offer period
  premium   price / raw close(pre) - 1, when the text gives a price
  locked0   entry day traded at one price (high = low): circuit-locked, no fill at the open

Usage: python control.py store.duckdb events.parquet episodes_bb.parquet out.parquet
"""

import sys

import duckdb
import numpy as np
import pandas as pd

store_path, ev_path, ep_path, out_path = sys.argv[1:5]
H = (1, 5, 20, 60)
CAP_BINS = [0, 500, 2000, 10000, 50000, np.inf]
MOM_BINS = [-np.inf, -0.3, -0.1, 0.1, 0.3, np.inf]

con = duckdb.connect(store_path, read_only=True)
con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
px = con.execute("""
    SELECT isin, trade_date, open, high, low, close, prev_close FROM prices_daily
    WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ','SM','ST') AND isin IS NOT NULL
      AND close > 0 AND prev_close > 0 AND open > 0
    QUALIFY row_number() OVER (PARTITION BY isin, trade_date ORDER BY series) = 1
    ORDER BY isin, trade_date
""").df()
cap = con.execute("""SELECT isin, trade_date AS cap_day, market_cap_cr FROM mkt_market_cap
                     WHERE isin IS NOT NULL AND market_cap_cr > 0""").df()
con.close()

px["d"] = (px["close"] / px["prev_close"]).clip(0.2, 5.0)
g = px.groupby("isin", sort=False)
px["adj_close"] = g["d"].cumprod()
px["adj_open"] = px["open"] / px["close"] * px["adj_close"]
px["mom_prev"] = (px["adj_close"] / g["adj_close"].shift(63) - 1).groupby(px["isin"]).shift(1)
px["trade_date"] = pd.to_datetime(px["trade_date"])
# entry day locked at a price band (high = low): the next-open buy would not have filled
LOCK = px.loc[px["high"] == px["low"], ["isin", "trade_date"]].assign(locked0=True)
px = px.drop(columns=["high", "low"])
cap["cap_day"] = pd.to_datetime(cap["cap_day"]) + pd.Timedelta(days=1)  # known next day
cap = cap.sort_values("cap_day").drop_duplicates(["isin", "cap_day"], keep="last")
px = pd.merge_asof(px.sort_values("trade_date"), cap, left_on="trade_date",
                   right_on="cap_day", by="isin", direction="backward")
px["cap_b"] = pd.cut(px["market_cap_cr"], CAP_BINS, labels=False)
px["mom_b"] = pd.cut(px["mom_prev"], MOM_BINS, labels=False)
px["cell"] = px["cap_b"] * 10 + px["mom_b"]

W_o = px.pivot(index="trade_date", columns="isin", values="adj_open").astype("float32")
W_c = px.pivot(index="trade_date", columns="isin", values="adj_close").astype("float32")
RAW = px.pivot(index="trade_date", columns="isin", values="close").astype("float32")
CELL = px.pivot(index="trade_date", columns="isin", values="cell").astype("float32")
del px, cap
days = W_o.index
cols = {k: i for i, k in enumerate(W_o.columns)}
O, C, CL = W_o.to_numpy(), W_c.to_numpy(), CELL.to_numpy()


def pos_on_or_after(d) -> int | None:
    i = days.searchsorted(pd.Timestamp(d))
    return int(i) if i < len(days) else None


def pre_pos(ts) -> int | None:
    """Index of the last session whose close (15:30 IST) came before `ts`."""
    ts = pd.Timestamp(ts).tz_convert("Asia/Kolkata")
    d = pd.Timestamp(ts.date())
    i = days.searchsorted(d)  # first session >= that calendar day
    if i < len(days) and days[i] == d and (ts.hour, ts.minute) >= (15, 30):
        return int(i)
    return int(i) - 1 if i > 0 else None


def window(key, i1, a1, i2, a2, cell):
    """(event return, peer-cell return) from price a1 at day i1 to price a2 at day i2."""
    if key not in cols or i1 is None or i2 is None or i1 < 0 or i2 >= len(days) or i2 <= i1 - 1:
        return np.nan, np.nan
    j = cols[key]
    A1, A2 = (O if a1 == "o" else C), (O if a2 == "o" else C)
    r = A2[i2, j] / A1[i1, j] - 1
    m = CL[i1] == cell if np.isfinite(cell) else np.zeros(CL.shape[1], bool)
    pr = A2[i2, m] / A1[i1, m] - 1
    pr = pr[np.isfinite(pr)]
    if len(pr) < 5:
        return float(r), np.nan
    lo, hi = np.quantile(pr, [0.01, 0.99])
    return float(r), float(np.clip(pr, lo, hi).mean())


ev = pd.read_parquet(ev_path)
ep = pd.read_parquet(ep_path)
ep["ep_key"] = "bb" + ep["ep"].astype(str)
ev = ev.merge(ep[["ep_key", "approval_ts"]], on="ep_key", how="left")
ev["t0"] = pd.to_datetime(ev["t0"])
out = []
for e in ev.to_dict("records"):
    key, i0 = e["isin"], pos_on_or_after(e["t0"])
    row = {"event_id": e["event_id"]}
    if key not in cols or i0 is None:
        out.append(row)
        continue
    j = cols[key]
    cell = CL[i0, j]
    row["cell"] = cell
    for h in H:
        r, p = window(key, i0, "o", i0 + h, "o", cell)
        row[f"f{h}"], row[f"mar_{h}"] = r, r - p
    ip = pre_pos(e["ts"])
    r, p = window(key, ip, "c", i0, "o", cell)
    row["gap"], row["mgap"], row["gap_sessions"] = r, r - p, (i0 - ip) if ip is not None else np.nan
    if ip is not None:
        r, p = window(key, ip - 20, "c", ip, "c", cell)
        row["run20"], row["mrun20"] = r, r - p
        rc = RAW.iat[ip, j]
        price = e.get("price")
        if price and np.isfinite(rc) and rc > 0:
            row["premium"] = price / rc - 1
    if e["kind"] == "bb_notice" and pd.notna(e.get("approval_ts")):
        ia = pre_pos(e["approval_ts"])
        if ia is not None and ia >= i0:
            r, p = window(key, i0, "o", ia, "c", cell)
            row["win_na"], row["mwin_na"], row["na_sessions"] = r, r - p, ia - i0 + 1
    rd = e.get("record_day")
    if e["kind"] in ("bb_first", "bb_approval", "bb_notice") and rd is not None and pd.notna(rd):
        ix = pos_on_or_after(rd)
        if ix is not None and ix > i0:
            r, p = window(key, i0, "o", ix, "o", cell)
            row["cap_ex"], row["mcap_ex"], row["ex_sessions"] = r, r - p, ix - i0
            r, p = window(key, i0, "o", ix + 20, "o", cell)
            row["cap_ex20"], row["mcap_ex20"] = r, r - p
            r, p = window(key, ix - 1, "c", ix, "o", cell)  # the ex-date gap itself
            row["exgap"], row["mexgap"] = r, r - p
    out.append(row)

res = ev.merge(pd.DataFrame(out), on="event_id", how="left")
res = res.merge(LOCK.rename(columns={"trade_date": "t0"}), on=["isin", "t0"], how="left")
res["locked0"] = res["locked0"].fillna(False).astype(bool)
res["cap_b"] = res["cell"] // 10
res["mom_b"] = res["cell"] % 10
res.to_parquet(out_path)
print("events", len(res), "matched mar_20", int(res["mar_20"].notna().sum()),
      "gap", int(res["mgap"].notna().sum()), "cap_ex", int(res["mcap_ex"].notna().sum()),
      "premium", int(res["premium"].notna().sum()), "win_na", int(res["mwin_na"].notna().sum()))
