"""Every insider sell disclosure on NSE (open market or ESOP mode) -> one row per (stock, IST
disclosure day) with features, abnormal returns from the next open against the equal-weight
universe (backtest event-study engine) and against characteristic-matched peers (panel.py).

ESOP-related rows are kept apart from the rest ("core"):
- mode = 'esop' (the filing itself says the shares sold came from an ESOP), or
- a market sell by a person who acquired shares under an ESOP in the prior 365 days.
Core features (value, people, stake) are computed from core rows only.

Usage: python build.py <store.duckdb> <panel_cache.npz> <out.parquet>
"""

import sys

import numpy as np
import pandas as pd
from panel import load_panel

from alphaprint.backtest.event_study import event_study
from alphaprint.core.store import Store

store_path, cache, out_path = sys.argv[1:4]
H = (5, 20, 60)

SQL = """
WITH it AS (
  SELECT isin, symbol, first_public_at,
         (first_public_at AT TIME ZONE 'Asia/Kolkata')::DATE AS pub_day,
         payload->>'txn_type' AS txn, payload->>'mode' AS mode,
         payload->>'person_category' AS cat,
         lower(trim(payload->>'person_name')) AS person,
         TRY_CAST(payload->>'value_inr' AS DOUBLE) AS value,
         TRY_CAST(payload->>'quantity' AS DOUBLE) AS qty,
         TRY_CAST(payload->>'pre_shares' AS DOUBLE) AS pre_sh,
         TRY_CAST(payload->>'pre_pct' AS DOUBLE) AS pre_pct,
         TRY_CAST(payload->>'post_pct' AS DOUBLE) AS post_pct,
         payload->>'txn_from' AS txn_from, payload->>'txn_to' AS txn_to
  FROM events
  WHERE event_type = 'insider_trade' AND isin IS NOT NULL
),
esop_acq AS (
  SELECT isin, person, first_public_at AS acq_at FROM it
  WHERE txn = 'buy' AND mode = 'esop'
),
sells AS (
  SELECT * FROM it WHERE txn = 'sell' AND mode IN ('market', 'esop')
  QUALIFY row_number() OVER (PARTITION BY isin, person, mode, qty, txn_from, txn_to
                             ORDER BY first_public_at) = 1
),
flag AS (
  SELECT s.*,
         s.mode = 'esop' OR EXISTS (
           SELECT 1 FROM esop_acq a
           WHERE a.isin = s.isin AND a.person = s.person
             AND a.acq_at <= s.first_public_at
             AND a.acq_at > s.first_public_at - INTERVAL 365 DAY) AS esop
  FROM sells s
),
buydays AS (
  SELECT DISTINCT isin, pub_day FROM it WHERE txn = 'buy' AND mode = 'market'
)
SELECT f.isin, any_value(f.symbol) AS symbol, f.pub_day, max(f.first_public_at) AS ts,
       count(*) FILTER (WHERE NOT esop) AS n_core,
       count(*) FILTER (WHERE esop) AS n_esop,
       bool_or(f.mode = 'esop') AS has_esop_mode,
       coalesce(sum(value) FILTER (WHERE NOT esop), 0) AS value,
       coalesce(sum(value) FILTER (WHERE esop), 0) AS esop_value,
       count(DISTINCT person) FILTER (WHERE NOT esop) AS n_people,
       bool_or(cat IN ('promoter', 'promoter_group')) FILTER (WHERE NOT esop) AS has_promoter,
       bool_or(cat = 'director') FILTER (WHERE NOT esop) AS has_director,
       bool_or(cat = 'kmp') FILTER (WHERE NOT esop) AS has_kmp,
       bool_or(cat = 'designated_person') FILTER (WHERE NOT esop) AS has_designated,
       bool_or(cat NOT IN ('promoter', 'promoter_group', 'director', 'kmp',
                           'designated_person')) FILTER (WHERE NOT esop) AS has_other,
       sum(greatest(pre_pct - post_pct, 0))
           FILTER (WHERE NOT esop AND post_pct < 100 AND pre_pct >= 0) AS stake_sold_pp,
       max(least(qty / pre_sh, 1.0)) FILTER (WHERE NOT esop AND pre_sh > 0) AS frac_sold,
       sum(value) FILTER (WHERE NOT esop AND cat IN ('promoter', 'promoter_group'))
           AS promoter_value,
       bool_or(b.isin IS NOT NULL) AS buy_same_day
FROM flag f LEFT JOIN buydays b ON b.isin = f.isin AND b.pub_day = f.pub_day
GROUP BY f.isin, f.pub_day
"""

with Store(store_path, read_only=True) as st:
    st.con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
    ev = st.con.execute(SQL).df()
    print("sell days", len(ev), "with core sells", int((ev.n_core > 0).sum()))
    ev = ev.sort_values(["isin", "pub_day"]).reset_index(drop=True)
    # other core sell-days in the same stock in the trailing 30 calendar days (a selling wave)
    core = ev[ev.n_core > 0][["isin", "pub_day"]].copy()
    core["pub_day"] = pd.to_datetime(core["pub_day"])
    waves = []
    for _, g in core.groupby("isin"):
        d = g["pub_day"].to_numpy()
        lo = np.searchsorted(d, d - np.timedelta64(30, "D"), side="left")
        waves.append(pd.Series(np.arange(len(d)) - lo, index=g.index))
    ev["prior_sell_days_30"] = pd.concat(waves).reindex(ev.index)
    ev["event_id"] = [f"s{i}" for i in range(len(ev))]
    res = event_study(st, ev, horizons=H, ts_col="ts")
    print("measured", len(res.events), "dropped", len(res.dropped))

table = res.events.merge(ev.drop(columns=["symbol", "ts", "isin"]), on="event_id", how="left")
del res

P = load_panel(store_path, cache)
table["t0"] = pd.to_datetime(table["t0"])
i0 = table["t0"].map(P.day_ix)
j = table["isin"].map(P.col)
ok = i0.notna() & j.notna()
table = table[ok].copy()
i0 = i0[ok].astype(int).to_numpy()
j = j[ok].astype(int).to_numpy()
table["market_cap_cr"] = P.mcap[i0, j]
table["ret63"] = P.ret63[i0, j]
table["cap_b"] = P.cap_b[i0, j]
table["mom_b"] = P.mom_b[i0, j]
for h in H:
    peer = np.full(len(table), np.nan)
    for k, (a, cb, mb) in enumerate(zip(i0, table["cap_b"], table["mom_b"], strict=True)):
        if a + h < len(P.days):
            peer[k] = P.peer_ret(a, a + h, int(cb), int(mb))
    table[f"c_{h}"] = peer
    table[f"mar_{h}"] = table[f"r_{h}"] - peer
table["value_pct_mcap"] = table["value"] / (table["market_cap_cr"] * 1e7) * 100
table["year"] = table["t0"].dt.year
table.to_parquet(out_path)
print("saved", out_path, len(table), "rows; mcap known",
      round(table["market_cap_cr"].notna().mean() * 100), "%; matched 20d",
      int(table["mar_20"].notna().sum()))
