"""Does an insider sell during an S1 hold predict the rest of the hold?

1. Rebuild S1 positions from the events, approximating the current rule: an insider open-market
   buy (any category) disclosed at as_of, entry at the next open t0, kept when at the close
   before t0 the company is worth Rs500-2,000 Cr, median daily value (60 sessions) >= Rs1 Cr
   and the 63-session return >= -30%; at most one entry per stock per 30 calendar days;
   held 60 trading days. (Pledge veto and the price floor are left out.)
2. For every position and every elapsed day k (0..59), the "remainder" return from the open of
   day t0+k to the open of t0+60: raw, minus the equal-weight universe, minus matched peers
   (same cap band x prior-return band on t0+k).
3. A sell signal at elapsed day k (core sell-day whose next open is t0+k, k >= 1) is compared
   with every position that has had no core sell by day k, at the same k: the difference is
   what exiting on the sell would have saved, relative to positions still held.
4. Veto: S1 entries with a core insider sell in the 30 calendar days before the buy, or on the
   same disclosure day, against those without.

Usage: python s1_exit.py <store.duckdb> <panel_cache.npz> <sells.parquet> <out_prefix> [rearm]
Writes <out_prefix>_positions.parquet and <out_prefix>_events.parquet, prints tables.
"""

import sys

import numpy as np
import pandas as pd
from panel import load_panel

from alphaprint.backtest.event_study import clustered_mean
from alphaprint.core.store import Store

store_path, cache, sells_path, out = sys.argv[1:5]
REARM_DAYS = int(sys.argv[5]) if len(sys.argv) > 5 else 30  # 0: every qualifying buy-day
HOLD = 60

BUYS = """
WITH b AS (
  SELECT isin, first_public_at,
         (first_public_at AT TIME ZONE 'Asia/Kolkata')::DATE AS pub_day,
         TRY_CAST(payload->>'value_inr' AS DOUBLE) AS value
  FROM events
  WHERE event_type = 'insider_trade' AND isin IS NOT NULL AND payload->>'txn_type' = 'buy'
    AND payload->>'mode' = 'market' AND TRY_CAST(payload->>'value_inr' AS DOUBLE) > 0
  QUALIFY row_number() OVER (
      PARTITION BY isin, lower(payload->>'person_name'), payload->>'quantity',
                   payload->>'txn_from', payload->>'txn_to' ORDER BY first_public_at) = 1
)
SELECT isin, pub_day, max(first_public_at) AS as_of, sum(value) AS buy_value
FROM b GROUP BY isin, pub_day ORDER BY as_of
"""

with Store(store_path, read_only=True) as st:
    st.con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
    buys = st.con.execute(BUYS).df()
P = load_panel(store_path, cache)
buys["as_of"] = pd.to_datetime(buys["as_of"]).dt.tz_convert("Asia/Kolkata")

# --- 1. S1 positions --------------------------------------------------------------------------
pos, last, qual = [], {}, []
for b in buys.itertuples(index=False):
    j = P.col.get(b.isin)
    i0 = P.next_day_ix(b.as_of)
    if j is None or i0 is None or i0 + HOLD >= len(P.days) or np.isnan(P.O[i0, j]):
        continue
    mc, liq, r63 = P.mcap[i0, j], P.med_val[i0, j], P.ret63[i0, j]
    if not (500 <= mc <= 2000) or not (liq >= 1e7) or not (r63 >= -0.30):
        continue
    qual.append((b.isin, i0))
    prev = last.get(b.isin)
    if prev is not None and b.as_of - prev < pd.Timedelta(days=REARM_DAYS):
        continue
    last[b.isin] = b.as_of
    pos.append({"isin": b.isin, "as_of": b.as_of, "i0": i0, "j": j, "buy_value": b.buy_value})
pos = pd.DataFrame(pos)
pos["t0"] = P.days[pos["i0"].to_numpy()]
print("S1 positions with a full 60-day window:", len(pos))

# --- 2. remainder returns for every elapsed day ----------------------------------------------
n = len(pos)
RAW = np.full((n, HOLD), np.nan)
EW = np.full((n, HOLD), np.nan)
MAR = np.full((n, HOLD), np.nan)
for p, (i0, j) in enumerate(zip(pos["i0"], pos["j"], strict=True)):
    iend = i0 + HOLD
    for k in range(HOLD):
        a = i0 + k
        if np.isnan(P.O[a, j]):
            continue  # no bar that day: cannot trade out at that open
        r = P.stock_ret(j, a, iend)
        RAW[p, k] = r
        EW[p, k] = r - P.ew_ret(a, iend)
        MAR[p, k] = r - P.peer_ret(a, iend, int(P.cap_b[a, j]), int(P.mom_b[a, j]))
pos["mar_60"] = MAR[:, 0]
pos["ar_60"] = EW[:, 0]
pos["raw_60"] = RAW[:, 0]

# --- 3. sells inside the hold ----------------------------------------------------------------
sells = pd.read_parquet(sells_path)
sells["t0"] = pd.to_datetime(sells["t0"])
sells["ts"] = pd.to_datetime(sells["ts"]).dt.tz_convert("Asia/Kolkata")
sells["i_s"] = sells["t0"].map(P.day_ix)
sells["core"] = sells["n_core"] > 0
by_isin = {k: g for k, g in sells.groupby("isin")}



def next20(j, a):
    """Matched abnormal return over the 20 sessions after the sell, whatever the hold."""
    if a + 20 >= len(P.days) or np.isnan(P.O[a, j]):
        return np.nan
    return P.stock_ret(j, a, a + 20) - P.peer_ret(a, a + 20, int(P.cap_b[a, j]),
                                                  int(P.mom_b[a, j]))


ev, first_core = [], np.full(n, HOLD, dtype=int)
veto_rows = []
for p, r in enumerate(pos.itertuples(index=False)):
    g = by_isin.get(r.isin)
    if g is None:
        veto_rows.append((False, False))
        continue
    pre = g[(g.ts < r.as_of) & (g.ts >= r.as_of - pd.Timedelta(days=30)) & g.core]
    same = g[(g.pub_day == pd.Timestamp(r.as_of.date())) & g.core]
    veto_rows.append((len(pre) > 0, len(same) > 0))
    inside = g[(g.i_s > r.i0) & (g.i_s < r.i0 + HOLD) & (g.ts > r.as_of)].sort_values("i_s")
    seen_core = False
    for s in inside.itertuples(index=False):
        k = int(s.i_s - r.i0)
        if s.core and not seen_core:
            first_core[p] = k
        ev.append({"p": p, "k": k, "t0_sell": s.t0, "first_core": s.core and not seen_core,
                   "core": s.core, "n_core": s.n_core, "n_esop": s.n_esop,
                   "value": s.value, "frac_sold": s.frac_sold, "n_people": s.n_people,
                   "stake_sold_pp": s.stake_sold_pp, "value_pct_mcap": s.value_pct_mcap,
                   "has_promoter": s.has_promoter, "has_director": s.has_director,
                   "has_kmp": s.has_kmp, "has_designated": s.has_designated,
                   "buy_same_day": s.buy_same_day,
                   "raw": RAW[p, k], "ar": EW[p, k], "mar": MAR[p, k],
                   "mar_20": next20(r.j, int(s.i_s))})
        seen_core = seen_core or s.core
pos["first_core_k"] = first_core
pos["veto_pre30"] = [v[0] for v in veto_rows]
pos["veto_same_day"] = [v[1] for v in veto_rows]
ev = pd.DataFrame(ev)

# baseline: positions with no core sell by day k, measured at k
base = {}
for k in range(1, HOLD):
    m = first_core > k
    base[k] = (np.nanmean(MAR[m, k]), np.nanmean(EW[m, k]), np.nanmean(RAW[m, k]))
ev["base_mar"] = ev["k"].map(lambda k: base[k][0])
ev["base_ar"] = ev["k"].map(lambda k: base[k][1])
ev["base_raw"] = ev["k"].map(lambda k: base[k][2])
ev["d_mar"] = ev["mar"] - ev["base_mar"]
ev["d_ar"] = ev["ar"] - ev["base_ar"]
ev["d_raw"] = ev["raw"] - ev["base_raw"]
ev["period"] = np.where(ev["t0_sell"] < "2024-01-01", "2020-23", "2024-26")
pos["period"] = np.where(pos["t0"] < "2024-01-01", "2020-23", "2024-26")
pos.to_parquet(f"{out}_positions.parquet")
ev.to_parquet(f"{out}_events.parquet")


def fmt(g, col):
    m = g[[col, "t0_sell" if "t0_sell" in g else "t0"]].dropna()
    if len(m) < 8:
        return ""
    c = clustered_mean(m[col].tolist(), m.iloc[:, 1].tolist())
    return f"{c['mean'] * 100:+.2f} ({c['t']:+.1f})"


def rows(frame, label):
    out_rows = []
    for per in ("2020-23", "2024-26"):
        g = frame[frame.period == per]
        out_rows.append({"group": label, "period": per, "n": len(g),
                         "mean k": round(g["k"].mean(), 1) if len(g) else np.nan,
                         "rest vs peers": fmt(g, "mar"), "rest vs all": fmt(g, "ar"),
                         "rest raw": fmt(g, "raw"),
                         "vs still-held, peers": fmt(g, "d_mar"),
                         "vs still-held, raw": fmt(g, "d_raw"),
                         "next 20d vs peers": fmt(g, "mar_20")})
    return out_rows


pd.set_option("display.width", 250)
print("\nAll positions, full 60-day hold:")
print(pd.DataFrame(rows(pos.assign(k=0, t0_sell=pos.t0, mar=pos.mar_60, ar=pos.ar_60,
                                   raw=pos.raw_60, d_mar=np.nan, d_raw=np.nan,
                                   mar_20=np.nan), "all S1 positions")).to_string(index=False))
print("positions with a core sell during the hold:",
      int((first_core < HOLD).sum()), "of", n)

core = ev[ev.core & ~ev.buy_same_day.fillna(False).astype(bool)]
first = core[core.first_core]
esop_only = ev[~ev.core]
groups = [
    (first, "first core sell"),
    (core, "every core sell-day"),
    (esop_only, "ESOP-only sell-day"),
    (first[first.has_promoter.fillna(False)], "first: promoter/group"),
    (first[~first.has_promoter.fillna(False) & (first.has_director.fillna(False)
                                                 | first.has_kmp.fillna(False))],
     "first: director/KMP"),
    (first[~first.has_promoter.fillna(False) & ~first.has_director.fillna(False)
           & ~first.has_kmp.fillna(False)], "first: designated/other"),
    (first[first.value < 1e6], "first: < Rs10 L"),
    (first[first.value.between(1e6, 1e7)], "first: Rs10 L-1 Cr"),
    (first[first.value > 1e7], "first: > Rs1 Cr"),
    (first[first.value_pct_mcap > 0.05], "first: > 0.05% of company"),
    (first[first.frac_sold >= 0.5], "first: sold >= half own holding"),
    (first[first.n_people >= 2], "first: 2+ sellers same day"),
    (first[first.n_esop > 0], "first: also ESOP sells that day"),
    (first[first.k <= 20], "first: within 20 sessions of entry"),
    (first[first.k > 20], "first: after 20 sessions"),
]
table = []
for frame, label in groups:
    table += rows(frame, label)
print("\nSells during the hold (rest = from the sell's next open to the planned exit):")
print(pd.DataFrame(table).to_string(index=False))



def diff(a, b, col="mar"):
    """Difference of two group means; SEs from date-clustered means, assumed independent."""
    ca = clustered_mean(a[col].dropna().tolist(), a.loc[a[col].notna(), "t0_sell"].tolist())
    cb = clustered_mean(b[col].dropna().tolist(), b.loc[b[col].notna(), "t0_sell"].tolist())
    d = ca["mean"] - cb["mean"]
    return f"{d * 100:+.2f} ({d / np.hypot(ca['se'], cb['se']):+.1f})"


print("\nVeto: S1 entries with a recent core insider sell, full 60-day hold:")
vt = []
for label, m in (("sell in prior 30 days", pos.veto_pre30),
                 ("sell same disclosure day", pos.veto_same_day),
                 ("neither", ~pos.veto_pre30 & ~pos.veto_same_day)):
    vt += rows(pos[m].assign(k=0, t0_sell=pos.t0, mar=pos.mar_60, ar=pos.ar_60, raw=pos.raw_60,
                             d_mar=np.nan, d_raw=np.nan, mar_20=np.nan), label)
print(pd.DataFrame(vt).to_string(index=False))
pv = pos.assign(t0_sell=pos.t0, mar=pos.mar_60, ar=pos.ar_60)
for per in ("2020-23", "2024-26"):
    q = pv[pv.period == per]
    none = q[~q.veto_pre30 & ~q.veto_same_day]
    for label, m in (("prior 30 days", q.veto_pre30), ("same day", q.veto_same_day),
                     ("either", q.veto_pre30 | q.veto_same_day)):
        print(f"  {per}: sell {label} minus neither: vs peers {diff(q[m], none)}"
              f" | vs all {diff(q[m], none, 'ar')} | n {int(m.sum())}")

# --- 5. held-state view: every core sell-day in a stock S1 would hold -----------------------
# Held = an S1-qualifying buy-day (no rearm) entered in the 60 sessions before the sell's
# entry day, and the stock still in the S1 size and liquidity range at the sell.
qual_by = pd.DataFrame(qual, columns=["isin", "i0"]).groupby("isin")["i0"].apply(np.sort)
s2 = sells[sells.core & ~sells.buy_same_day.fillna(False).astype(bool)
           & sells.i_s.notna()].copy()


def held(row):
    arr = qual_by.get(row["isin"])
    if arr is None:
        return False
    i = int(row["i_s"])
    return bool(((arr < i) & (arr >= i - HOLD)).any())


s2["held"] = s2.apply(held, axis=1)
band = s2.market_cap_cr.between(500, 2000) & (s2.median_value >= 1e7)
s2["period"] = np.where(s2.t0 < "2024-01-01", "2020-23", "2024-26")
hv = []
for label, m in (("held by S1, in band", s2.held & band),
                 ("not held, in band", ~s2.held & band),
                 ("held: promoter/group", s2.held & band & s2.has_promoter.fillna(False)),
                 ("held: value > Rs1 Cr", s2.held & band & (s2.value > 1e7)),
                 ("held: > 0.05% of company", s2.held & band & (s2.value_pct_mcap > 0.05)),
                 ("held: 2+ sellers", s2.held & band & (s2.n_people >= 2))):
    for per in ("2020-23", "2024-26"):
        g = s2[m & (s2.period == per)]
        row = {"group": label, "period": per, "n": len(g)}
        for h in (5, 20, 60):
            row[f"{h}d vs peers"] = fmt(g.assign(t0_sell=g.t0), f"mar_{h}")
        row["60d vs all"] = fmt(g.assign(t0_sell=g.t0), "ar_60")
        hv.append(row)
print("\nHeld-state view, fixed horizons from the sell's next open:")
print(pd.DataFrame(hv).to_string(index=False))
s2[s2.held & band].to_parquet(f"{out}_held_sells.parquet")
