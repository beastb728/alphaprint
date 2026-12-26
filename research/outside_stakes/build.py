"""Every SAST Regulation 29 acquisition disclosure on NSE -> one row per (stock, IST disclosure
day, promoter flag) with acquirer features, then abnormal returns from the next open via the
backtest event-study engine.

Reg 29(1): an acquirer reaches 5% or more. Reg 29(2): a holder of 5% or more changes by 2%.
Promoter acquisitions are kept as a comparison group (flag `is_promoter`).

Usage: python build.py <store.duckdb> <out.parquet>
(the store must also hold `mkt_market_cap`, as data/research/full.duckdb does)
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
WITH raw AS (
  SELECT isin, symbol, first_public_at,
         (first_public_at AT TIME ZONE 'Asia/Kolkata')::DATE AS pub_day,
         payload->>'acquirer_name' AS acquirer,
         payload->>'regulation' AS regulation,
         payload->>'mode' AS mode,
         payload->>'instrument' AS instrument,
         payload->>'is_promoter' = 'true' AS is_promoter,
         TRY_CAST(payload->>'pre_pct' AS DOUBLE) AS pre_pct,
         TRY_CAST(payload->>'post_pct' AS DOUBLE) AS post_pct,
         TRY_CAST(payload->>'change_pct' AS DOUBLE) AS change_pct,
         TRY_CAST(payload->>'txn_to' AS DATE) AS txn_to,
         payload->>'txn_from' AS txn_from
  FROM events
  WHERE source = 'nse_sast29' AND payload->>'txn_type' = 'acquisition' AND isin IS NOT NULL
),
dedup AS (  -- same acquirer, dates and resulting stake filed twice (revision) counts once
  SELECT * FROM raw
  QUALIFY row_number() OVER (PARTITION BY isin, lower(acquirer), txn_from, txn_to, post_pct
                             ORDER BY first_public_at) = 1
)
SELECT isin, any_value(symbol) AS symbol, pub_day, is_promoter,
       min(first_public_at) AS ts,
       count(*) AS n_filings,
       count(DISTINCT lower(acquirer)) AS n_acquirers,
       -- the largest change of the day describes the event
       arg_max(acquirer, coalesce(change_pct, 0)) AS acquirer,
       arg_max(regulation, coalesce(change_pct, 0)) AS regulation,
       arg_max(mode, coalesce(change_pct, 0)) AS mode,
       arg_max(instrument, coalesce(change_pct, 0)) AS instrument,
       arg_max(pre_pct, coalesce(change_pct, 0)) AS pre_pct,
       arg_max(post_pct, coalesce(change_pct, 0)) AS post_pct,
       max(change_pct) AS change_pct,
       bool_or(regulation = 'Reg29(1)') AS any_29_1,
       median(date_diff('day', txn_to, pub_day)) AS lag_days
FROM dedup GROUP BY isin, pub_day, is_promoter
"""

# --- acquirer classification from the name (order matters: first match wins) ---
TRUSTEE = re.compile(
    r"catalyst trustee|trusteeship|citicorp international|vistra|sbicap trustee|idbi trustee|axis trustee|beacon trustee|"
    r"milestone trustee|glas |debenture|security trustee|universal trustee|"
    r"mitcon credentia|ambit trustee|on behalf of (the )?lenders|facility agent|"
    r"\bas (the )?(security )?agent|lenders?\b", re.IGNORECASE)
MF = re.compile(r"mutual fund|\bmf\b|asset management|\bamc\b|trustee (company|private|pvt)|"
                r"trustee limited|trustee ltd|trustees? co", re.IGNORECASE)
INSURER = re.compile(r"insurance|assurance|life corporation", re.IGNORECASE)
BANK_NBFC = re.compile(r"\bbank\b|finance|financial services|capital (first|float)|"
                       r"credit|housing development|fincorp|nbfc|leasing", re.IGNORECASE)
FOREIGN = re.compile(
    r"\bfund\b|\bfunds\b|\binc\b|\bllc\b|\blp\b|\bl\.p\b|\bpcc\b|\bsicav\b|\bplc\b|"
    r"\bpte\b|\bgmbh\b|\bs\.a\b|advisors|advisers|partners|master|opportunit|"
    r"\bholdings? (ltd|limited)\b|mauritius|singapore|cayman|global (fund|equity|opportunit|master)|emerging|"
    r"investment (trust|management)|fmr|fidelity|vanguard|blackrock|morgan stanley|"
    r"goldman|nomura|societe|bnp|citigroup|ubs|jpmorgan|abu dhabi|government of|"
    r"norges|smallcap world|wasatch|kuwait|qatar", re.IGNORECASE)
AIF = re.compile(r"\baif\b|alternative investment|category (i|ii|iii)|scheme|trust\b", re.IGNORECASE)
CORP = re.compile(r"private limited|pvt\.? ?ltd|\blimited\b|\bltd\b|\bllp\b|corporation|"
                  r"enterprises|industries|ventures|company|\bco\b|huf|trust", re.IGNORECASE)
# well-known Indian individual investors and their vehicles (name fragments, lower case)
KNOWN = [
    "kacholia", "vijay kedia", "kedia securities", "mukul agrawal", "mukul mahavir",
    "param capital", "dolly khanna", "rajiv khanna", "singhania", "abakkus", "kela",
    "akash bhanshali", "damani", "porinju", "equity intelligence", "jhunjhunwala",
    "rare enterprises", "rare investments", "nemish", "enam", "anil kumar goel",
    "ashish dhawan", "dilip kumar lakhi", "shankar sharma", "hitesh ramji javeri",
    "ajay upadhyaya", "bharat jayantilal shah", "sanjay dangi", "dhawal shah",
    "manish jain", "vallabh bhanshali", "sunil kumar bhatia", "girish gulati",
    "authum", "minerva ventures", "plutus wealth", "bengal finance", "malabar india",
    "nalanda", "ace investment", "rakesh radheyshyam jhunjhunwala", "ramesh damani",
    "basant maheshwari", "chandrakant sampat", "satpal khattar", "hemendra kothari",
    "vikas khemani", "carnelian", "massachusetts institute", "ajay kumar upadhyaya",
]


def classify(name: str) -> str:
    n = name.lower() if isinstance(name, str) else ""
    if TRUSTEE.search(n) or "pledge" in n:
        return "trustee/lender"
    if any(k in n for k in KNOWN):
        return "known investor"
    if INSURER.search(n):
        return "insurer"
    if MF.search(n):
        return "mutual fund"
    if BANK_NBFC.search(n):
        return "bank/nbfc"
    if FOREIGN.search(n):
        return "foreign fund"
    if AIF.search(n):
        return "aif/trust"
    if CORP.search(n):
        return "corporate"
    return "individual"


def mode_class(m: str) -> str:
    m = m.lower() if isinstance(m, str) else ""
    if re.search(r"pledge|invoc|encumb|enforce", m):
        return "pledge/invocation"
    if re.search(r"open market|market purchase|secondary market|stock exchange", m):
        return "market"
    if re.search(r"preferential|allot|rights|public issue|conversion|warrant|qip|sweat", m):
        return "allotment"
    if re.search(r"scheme|merger|amalgam|open offer|delist|transmission|gift|inter.?se", m):
        return "scheme/transfer"
    if re.search(r"off.?market|block|bulk", m):
        return "off-market"
    return "other"


with Store(store_path, read_only=True) as st:
    st.con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
    ev = st.con.execute(SQL).df()
    print("acquisition days", len(ev), "outside", int((~ev.is_promoter).sum()))
    ev["acq_class"] = ev["acquirer"].map(classify)
    ev["mode_class"] = ev["mode"].map(mode_class)

    # first outside-acquirer event in this stock in 365 days
    ev = ev.sort_values(["isin", "is_promoter", "pub_day"]).reset_index(drop=True)
    prev = ev.groupby(["isin", "is_promoter"])["pub_day"].shift()
    ev["days_since_prev"] = (pd.to_datetime(ev["pub_day"]) - pd.to_datetime(prev)).dt.days
    ev["first_in_year"] = ev["days_since_prev"].isna() | (ev["days_since_prev"] > 365)
    ev["event_id"] = [f"s{i}" for i in range(len(ev))]

    # one year at a time keeps the wide price panel inside the 2.5 GB memory cap
    parts, n_drop = [], 0
    for yr, chunk in ev.groupby(pd.to_datetime(ev["pub_day"]).dt.year):
        res = event_study(st, chunk, horizons=(1, 5, 10, 20, 40, 60), ts_col="ts")
        parts.append(res.events)
        n_drop += len(res.dropped)
        print(yr, "measured", len(res.events), "dropped", len(res.dropped), flush=True)
        del res
        gc.collect()
    table = pd.concat(parts, ignore_index=True)
    print("measured", len(table), "dropped", n_drop)

    px = st.con.execute("""
        SELECT isin, trade_date, close FROM prices_daily
        WHERE exchange = 'NSE' AND series IN ('EQ','BE','BZ','SM','ST') AND isin IS NOT NULL
          AND isin IN (SELECT DISTINCT isin FROM events WHERE source = 'nse_sast29')
        QUALIFY row_number() OVER (PARTITION BY isin, trade_date ORDER BY series) = 1
    """).df()
    cap = st.con.execute("""SELECT isin, trade_date AS cap_day, market_cap_cr FROM mkt_market_cap
                            WHERE isin IS NOT NULL AND market_cap_cr > 0""").df()

px = px.sort_values(["isin", "trade_date"])
g = px.groupby("isin")["close"]
px["ret63"] = g.pct_change(63, fill_method=None)
px["trade_date"] = pd.to_datetime(px["trade_date"])

table = table.merge(ev.drop(columns=["symbol", "ts", "isin"]), on="event_id", how="left")
table["t0"] = pd.to_datetime(table["t0"])
table["asof_key"] = table["t0"] - timedelta(days=1)
look = px[["isin", "trade_date", "ret63"]].rename(columns={"trade_date": "asof_day"})
table = pd.merge_asof(table.sort_values("asof_key"), look.sort_values("asof_day"),
                      left_on="asof_key", right_on="asof_day", by="isin", direction="backward")
cap["cap_day"] = pd.to_datetime(cap["cap_day"])
cap = cap.sort_values("cap_day").drop_duplicates(["isin", "cap_day"])
table = pd.merge_asof(table.sort_values("asof_key"), cap, left_on="asof_key",
                      right_on="cap_day", by="isin", direction="backward")
table["year"] = table["t0"].dt.year
for h in (1, 5, 10, 20, 40, 60):
    table[f"net_{h}"] = table[f"ar_{h}"] - table["cost"]
table["crossed5"] = (table["pre_pct"].fillna(0) < 5) & (table["post_pct"] >= 5)
table.to_parquet(out_path)
print("saved", out_path, len(table), "rows;",
      "mcap known", round(table["market_cap_cr"].notna().mean() * 100), "%")
print(table[~table.is_promoter].groupby("acq_class").size().to_string())
print(table[~table.is_promoter].groupby("mode_class").size().to_string())
