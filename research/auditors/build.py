"""Every BSE auditor-resignation announcement -> one row per (stock, IST day) with a reason
class, then abnormal returns from the next open via the backtest event-study engine.

Usage: python build.py <store.duckdb> <out.parquet>   (store also holds mkt_market_cap)
"""

import gc
import re
import sys
from datetime import timedelta

import pandas as pd

from alphaprint.backtest.event_study import event_study
from alphaprint.core.store import Store

store_path, out_path = sys.argv[1:3]

SQL = """
SELECT isin, any_value(symbol) AS symbol,
       (first_public_at AT TIME ZONE 'Asia/Kolkata')::DATE AS pub_day,
       min(first_public_at) AS ts, count(*) AS n_ann,
       string_agg(lower(coalesce(payload->>'subject','') || ' | ' || coalesce(payload->>'headline','')
                  || ' | ' || coalesce(payload->>'body','')), ' || ') AS text,
       bool_or(payload->>'category' = 'Board Meeting') AS board_meeting
FROM events
WHERE event_type = 'auditor_resignation' AND isin IS NOT NULL
GROUP BY isin, pub_day
"""

# reason classes from the announcement text (first match wins). The PDF letters carry the
# full reason and are not parsed, so most fall in "plain resignation".
RED = re.compile(r"non.?cooperat|not (been )?provid|non.?provision|lack of (information|"
                 r"cooperation)|unable to (obtain|get)|insufficient|irregular|fraud|"
                 r"concern|disagree|non.?payment|fees? (not|unpaid)|qualified|"
                 r"management (did not|has not)|access", re.I)
ROUTINE = re.compile(r"complet\w* (of )?(the )?(their |his |its )?(tenure|term)|end of (the )?"
                     r"(tenure|term)|expiry|rotation|re.?appoint|merger of (the )?audit|"
                     r"(firm|network) (merger|reorgan)|retire|casual vacancy", re.I)
PREOCC = re.compile(r"pre.?occupation|other (professional )?(commitments|assignments)|"
                    r"personal reason|health|workload|peer review|ineligib|disqualif|"
                    r"increase(d)? in (audit )?fees?|fee", re.I)


def reason(t: str) -> str:
    if RED.search(t):
        return "red flag"
    if ROUTINE.search(t):
        return "routine (term/rotation)"
    if PREOCC.search(t):
        return "pre-occupation/eligibility/fees"
    return "plain resignation"


with Store(store_path, read_only=True) as st:
    st.con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
    ev = st.con.execute(SQL).df()
    ev["reason"] = ev["text"].map(reason)
    ev["cfo_too"] = ev["text"].str.contains(r"\bcfo\b|chief financial|company secretary",
                                             regex=True)
    ev = ev.sort_values(["isin", "pub_day"]).reset_index(drop=True)
    prev = ev.groupby("isin")["pub_day"].shift()
    ev["days_since_prev"] = (pd.to_datetime(ev["pub_day"]) - pd.to_datetime(prev)).dt.days
    ev["repeat_365"] = ev["days_since_prev"].le(365).fillna(False)
    ev["event_id"] = [f"a{i}" for i in range(len(ev))]
    print("auditor days", len(ev))
    print(ev["reason"].value_counts().to_string())

    parts, n_drop = [], 0
    for yr, chunk in ev.groupby(pd.to_datetime(ev["pub_day"]).dt.year):
        res = event_study(st, chunk.drop(columns=["text"]),
                          horizons=(1, 5, 10, 20, 40, 60), ts_col="ts")
        parts.append(res.events)
        n_drop += len(res.dropped)
        print(yr, "measured", len(res.events), "dropped", len(res.dropped), flush=True)
        del res
        gc.collect()
    table = pd.concat(parts, ignore_index=True)

    px = st.con.execute("""
        SELECT isin, trade_date, close, close * volume AS value FROM prices_daily
        WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ','SM','ST') AND isin IS NOT NULL
          AND isin IN (SELECT DISTINCT isin FROM events WHERE event_type='auditor_resignation')
        QUALIFY row_number() OVER (PARTITION BY isin, trade_date ORDER BY series) = 1
    """).df()
    cap = st.con.execute("""SELECT isin, trade_date AS cap_day, market_cap_cr FROM mkt_market_cap
                            WHERE isin IS NOT NULL AND market_cap_cr > 0""").df()

px = px.sort_values(["isin", "trade_date"])
g = px.groupby("isin")
px["ret63"] = g["close"].pct_change(63, fill_method=None)
px["med_value"] = g["value"].transform(lambda s: s.rolling(60, min_periods=20).median())
px["trade_date"] = pd.to_datetime(px["trade_date"])

table = table.merge(ev.drop(columns=["symbol", "ts", "isin", "text"]), on="event_id", how="left")
table["t0"] = pd.to_datetime(table["t0"])
table["asof_key"] = table["t0"] - timedelta(days=1)
look = px[["isin", "trade_date", "ret63", "med_value"]].rename(columns={"trade_date": "asof_day"})
table = pd.merge_asof(table.sort_values("asof_key"), look.sort_values("asof_day"),
                      left_on="asof_key", right_on="asof_day", by="isin", direction="backward")
cap["cap_day"] = pd.to_datetime(cap["cap_day"])
cap = cap.sort_values("cap_day").drop_duplicates(["isin", "cap_day"])
table = pd.merge_asof(table.sort_values("asof_key"), cap, left_on="asof_key",
                      right_on="cap_day", by="isin", direction="backward")
table["year"] = table["t0"].dt.year
table.to_parquet(out_path)
print("saved", out_path, len(table), "rows; mcap known",
      round(table["market_cap_cr"].notna().mean() * 100), "%")
