"""Quarterly results announcements on BSE -> one row per (stock, results release) with the
earnings announcement return (EAR), abnormal volume, and forward returns from the open after
the EAR window against characteristic-matched peers and against all NSE stocks.

Timing (point in time, from `first_public_at`):
- d0 = the first NSE session that can react: the filing day itself if filed on a trading day
  before 15:30 IST, otherwise the next session.
- EAR window = close(d0-1) -> close(d0+1): two sessions, so a filing at 16:00 on day D gets
  close(D) -> close(D+2) and one at 11:00 gets close(D-1) -> close(D+1).
- Entry = open(d0+2), the session after the EAR window closes; exits at open(entry+h).

Peers: every NSE stock in the same market-cap band x prior-63-session-return band, both as
known at close(d0-1), i.e. before the results. The peer EAR uses the same two-day window and
the peer forward returns the same entry day, so the reaction never counts as profit.

A results release is the earliest qualifying filing in a cluster: BSE category "Result" (minus
related-party, newspaper, presentation and similar follow-ups) or a "Board Meeting" outcome
whose subject mentions results. A filing more than 30 days after the stock's previous
qualifying filing starts a new release.

Prices are chained from close/prev_close (panel.py), as in research/outside_stakes/control.py.

Usage: python build.py <store.duckdb> <out.parquet>
"""

import re
import sys

import duckdb
import numpy as np
import pandas as pd

import panel

store_path, out_path = sys.argv[1:3]
H = (5, 20, 40, 60)
GAP_DAYS = 30

con = duckdb.connect(store_path, read_only=True)
con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")

# ---------------------------------------------------------------- results filings
fil = con.execute("""
    SELECT isin, first_public_at AT TIME ZONE 'Asia/Kolkata' AS ts_ist,
           payload->>'category' AS category, payload->>'subject' AS subject
    FROM events
    WHERE source = 'bse_ann' AND event_type = 'announcement' AND isin IS NOT NULL
      AND (payload->>'category' = 'Result'
           OR (payload->>'category' = 'Board Meeting'
               AND regexp_matches(lower(payload->>'subject'), 'outcome')
               AND regexp_matches(lower(payload->>'subject'), 'result')))
""").df()
SKIP = re.compile(
    r"related part|23 ?\(9\)|regulation 23|newspaper|publication|advertis|presentation|"
    r"press release|transcript|earnings call|conference call|analyst|investor meet|deviation|"
    r"declaration (regarding|pursuant|under|of unmodified|on)|33 ?\(3\) ?\(d\)|unmodified|"
    r"non.?applicab|resubmission|re-submission|corrected|revised|clarification|cirp|"
    r"insolvency|intimation of board meeting|will be held|prior intimation",
    re.IGNORECASE)
subj = fil["subject"].fillna("").str.replace(r"^.*? - \d+ - ", "", regex=True)
fil = fil[~subj.str.contains(SKIP)].copy()
print("qualifying filings", len(fil), "(of which board-meeting outcomes",
      int((fil.category == "Board Meeting").sum()), ")")

# ---------------------------------------------------------------- price panel
P = panel.load(con)
con.close()
T, N, isins, cal = P.T, P.N, P.isins, P.cal
C, O, Cf, cell = P.C, P.O, P.Cf, P.cell
# For an event whose d0 is row t: EAR window close(t-1)->close(t+1); entry open(t+2).
ear_raw = panel.shift_up(C, 1) / np.vstack([np.full((1, N), np.nan, np.float32), C[:-1]]) - 1
ear_cell, ear_mkt = panel.cell_and_market_means(P, ear_raw)
fw = panel.forward(P, 2, H)
print("peer means done", flush=True)

# ---------------------------------------------------------------- events
fil = fil[fil["isin"].isin(isins)].copy()
ts = pd.to_datetime(fil["ts_ist"])
day = ts.dt.normalize()
pos = cal.searchsorted(day)  # first session on or after the filing day
on_day = (pos < T) & (cal[np.minimum(pos, T - 1)] == day)
after_close = (ts.dt.hour * 60 + ts.dt.minute) >= 15 * 60 + 30
fil["d0"] = np.where(on_day & after_close, pos + 1, pos)
fil["ts_ist"] = ts
fil = fil[fil["d0"] < T].sort_values(["isin", "ts_ist"])
gap = fil.groupby("isin")["ts_ist"].diff().dt.days
fil["new"] = gap.isna() | (gap > GAP_DAYS)
fil["rel"] = fil.groupby("isin")["new"].cumsum()
ev = (fil.groupby(["isin", "rel"])
         .agg(ts_ist=("ts_ist", "first"), d0=("d0", "first"), n_filings=("d0", "size"),
              first_cat=("category", "first"), subject=("subject", "first"))
         .reset_index())
print("results releases", len(ev))

t = ev["d0"].to_numpy()
j = isins.get_indexer(ev["isin"])
ok = (t >= 1) & (t + 2 < T)
ev, t, j = ev[ok].reset_index(drop=True), t[ok], j[ok]
c = cell[t, j]
cc = np.where(c >= 0, c, 0)
ev["d0_date"] = cal[t]
ev["entry_date"] = cal[t + 2]
ev["market_cap_cr"] = P.cap_prev[t, j]
ev["ret63"] = P.mom_prev[t, j]
ev["cell"] = c
ev["ear_raw"] = ear_raw[t, j]
ev["ear"] = np.where(c >= 0, ear_raw[t, j] - ear_cell[t, cc], np.nan)
ev["ear_mkt"] = ear_raw[t, j] - ear_mkt[t]
# day-by-day pieces of the reaction and the run-up into the results
Cm1 = C[t - 1, j]
ev["ret_d0"] = C[t, j] / Cm1 - 1
ev["ret_d1"] = C[t + 1, j] / C[t, j] - 1
ev["gap_entry"] = O[t + 2, j] / C[t + 1, j] - 1  # overnight move into the entry open
ev["runup20"] = Cm1 / Cf[np.maximum(t - 21, 0), j] - 1
# abnormal volume: mean traded value on d0, d0+1 vs median of the 60 sessions before d0
base = panel.median_value(P, t, j)
ev["vol_base"] = base
ev["abn_vol"] = (np.nan_to_num(P.V[t, j]) + np.nan_to_num(P.V[t + 1, j])) / 2 / base
# liquidity and cost at entry: median value of the 60 sessions before the entry day
ev["median_value"] = panel.median_value(P, t + 2, j)
ev["cost"] = panel.round_trip_cost(ev["median_value"])
ev["entered"] = np.isfinite(O[t + 2, j])
for h in H:
    f, fcell, fmkt = fw[h]
    ev[f"r_{h}"] = f[t, j]
    ev[f"ar_{h}"] = f[t, j] - fmkt[t]  # vs all NSE stocks (equal weight)
    ev[f"mar_{h}"] = np.where(c >= 0, f[t, j] - fcell[t, cc], np.nan)  # vs matched peers
ev["year"] = ev["d0_date"].dt.year
ev["quarter"] = ev["d0_date"].dt.to_period("Q").astype(str)
ev["hour"] = ev["ts_ist"].dt.hour
ev = ev.drop(columns=["rel"])
ev.to_parquet(out_path)
print("saved", out_path, len(ev), "releases;", int(ev["ear"].notna().sum()), "with EAR;",
      int((ev["entered"] & ev["mar_20"].notna()).sum()), "with 20d matched return")
print(ev.groupby("year").agg(n=("isin", "size"), ear=("ear", "count"),
                             mar60=("mar_60", "count")).to_string())
