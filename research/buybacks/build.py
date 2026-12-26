"""BSE buyback and takeover open-offer announcements -> episodes and stage events, then
abnormal returns from the next open via the backtest event-study engine.

Buybacks: every BSE announcement whose subject or headline mentions a buyback of equity
(debentures, bonds and commercial paper are dropped). Each row gets a stage from its text:
notice (board meeting "to consider"), approval (board outcome), pa, dlof, lof, record, open,
close, daily (open-market daily reports), shareholder, dropped, other. Rows of one stock less
than 150 days apart form one episode. Episode type: tender if it has a record date / letter
of offer or says "tender"; open market if it has daily reports or says "open market".
Price: the first "price of Rs X" in any episode text (approval PDFs are not parsed, so the
price often comes from a later announcement that repeats it; the board fixes it at approval).

Open offers: BSE subcategories "Open Offer", "Open Offer - Updates", "Public Announcement-Open
Offer" plus subjects that say open offer. Rows of one stock less than 180 days apart form one
episode; the first row is the public announcement (PA) date. Regulation class from the text.

Event rows (one per kind, stock, IST day):
  bb_first     first buyback news of the episode (notice, approval or PA, whichever first)
  bb_notice    board-meeting notice, when it came before the approval
  bb_approval  board approval that followed a separate notice (second stage)
  bb_record    record-date intimation (tender)
  bb_close     first closure / post-buyback announcement
  oo_pa        first open-offer announcement of the episode
  oo_open      tendering period opens (pre-offer advertisement)
  oo_post      post-offer advertisement / shares tendered

Usage: python build.py <store.duckdb> <out_dir>
writes out_dir/episodes_bb.parquet, episodes_oo.parquet, events.parquet
"""

import gc
import re
import sys
from datetime import timedelta

import pandas as pd
from dateutil import parser as dparser

from alphaprint.backtest.event_study import event_study
from alphaprint.core.store import Store

store_path, out_dir = sys.argv[1:3]

SQL = r"""
SELECT isin, symbol, first_public_at AS ts, payload->>'subcategory' AS sub,
       regexp_replace(coalesce(payload->>'subject',''), '^.*? - \d+ - ', '') AS subj,
       payload->>'headline' AS head
FROM events WHERE source='bse_ann' AND event_type='announcement' AND isin IS NOT NULL
 AND (lower(payload->>'subject') LIKE '%buy%back%' OR lower(payload->>'headline') LIKE '%buy%back%'
      OR payload->>'subcategory' ILIKE '%buy%back%'
      OR payload->>'subcategory' ILIKE '%open offer%' OR lower(payload->>'subject') LIKE '%open offer%')
"""

DEBT = re.compile(r"debenture|\bncds?\b|\bbonds?\b|commercial paper|\bnotes\b")
PRICE = re.compile(r"(?:price of|bought back at|price not exceeding|at a price|price being|"
                   r"maximum (?:buy.?back )?price(?: of)?)\s*(?:upto |up to )?"
                   r"(?:rs\.?|inr|₹|\?)\s*([0-9][0-9,]*(?:\.[0-9]+)?)")
PRICE2 = re.compile(r"(?:rs\.?|inr|₹|\?)\s*([0-9][0-9,]*(?:\.[0-9]+)?)\s*(?:/-)?\s*(?:\([^)]{0,60}\)\s*)?"
                    r"per (?:fully paid[- ]up )?(?:equity )?share")
DATE = re.compile(r"(\d{1,2}(?:st|nd|rd|th)?[\s\-/.]*(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|"
                  r"nov|dec)[a-z]*[\s,\-/.]*\d{4}|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|"
                  r"dec)[a-z]*\s+\d{1,2}(?:st|nd|rd|th)?,?\s*\d{4}|\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4})")


def bb_stage(t: str, s: str) -> str:
    if s.startswith("Daily Buy Back") or re.search(r"daily (report|buy.?back)", t):
        return "daily"
    if re.search(r"not to proceed|decided not|not to (recommend|buy)|withdraw|drop(ped)? the "
                 r"(proposal|buy)|defer", t):
        return "dropped"
    if (re.search(r"is scheduled on|will be held|to consider|board to consider|meeting intimation|"
                  r"prior intimation|notice is hereby given", t) and "outcome" not in t
            and "approved" not in t):
        return "notice"
    if re.search(r"extinguish|closure|post.?buy.?back|post.?offer|completion|completed|closing of|"
                 r"clos(e|ed|ing) (of )?(the )?buy", t):
        return "close"
    if re.search(r"record dat", t) and "outcome" not in t:
        return "record"
    if "draft letter of offer" in t:
        return "dlof"
    if "letter of offer" in t:
        return "lof"
    if re.search(r"offer opening|opening (public )?(announcement|advertisement)|commencement|"
                 r"opening of (the )?buy", t):
        return "open"
    if re.search(r"outcome|approv|board resolution", t):
        return "approval"
    if "public announcement" in t:
        return "pa"
    if re.search(r"postal ballot|\begm\b|special resolution|scrutini|shareholders?'? resolution", t):
        return "shareholder"
    return "other"


def oo_stage(t: str) -> str:
    if re.search(r"withdraw", t):
        return "withdrawn"
    if re.search(r"post.?offer|tendered|subscribed|completion", t):
        return "post"
    if re.search(r"pre.?offer|offer opening|tendering period|dispatch", t):
        return "open"
    if re.search(r"independent director|\bidc\b", t):
        return "idc"
    if "draft letter of offer" in t or "letter of offer" in t:
        return "lof"
    if "detailed public statement" in t:
        return "dps"
    if "public announcement" in t or "intimation of open offer" in t:
        return "pa"
    return "other"


def oo_reg(t: str) -> str:
    if re.search(r"regulations? 6\b|voluntary", t):
        return "voluntary (Reg 6)"
    if re.search(r"delist", t):
        return "delisting"
    if re.search(r"(regulations? |and |& |, )4\b|4 read with|3\(1\) and 4", t):
        return "control (Reg 4)"
    if "3(1)" in t:
        return "substantial (Reg 3(1))"
    if "3(2)" in t:
        return "creeping (Reg 3(2))"
    return "unknown"


def first_price(texts) -> float | None:
    for t in texts:
        m = PRICE.search(t) or PRICE2.search(t)
        if m:
            v = float(m.group(1).replace(",", ""))
            if v > 0:
                return v
    return None


def parse_date(t: str, after):
    """First date in the text on or after `after` (record date parse)."""
    for m in DATE.finditer(t):
        try:
            d = dparser.parse(re.sub(r"(st|nd|rd|th)\b", "", m.group(1)), dayfirst=True,
                              fuzzy=True).date()
        except (ValueError, OverflowError):
            continue
        if after <= d <= after + timedelta(days=90):
            return d
    return None


def episodes(df: pd.DataFrame, gap_days: int) -> pd.Series:
    df = df.sort_values(["isin", "ts"])
    gap = df.groupby("isin")["ts"].diff().dt.days
    new = gap.isna() | (gap > gap_days)
    return new.cumsum()


with Store(store_path, read_only=True) as st:
    st.con.execute("SET memory_limit='1GB'; SET threads=1; SET preserve_insertion_order=false")
    raw = st.con.execute(SQL).df()
    raw["ts"] = pd.to_datetime(raw["ts"], utc=True).dt.tz_convert("Asia/Kolkata")
    raw["sub"] = raw["sub"].fillna("")
    raw["t"] = (raw["subj"].fillna("") + " | " + raw["head"].fillna("")).str.lower()
    raw["day"] = raw["ts"].dt.date
    print("rows", len(raw))

    # ---------------- buybacks ----------------
    bb = raw[raw["t"].str.contains(r"buy.?back") & ~raw["sub"].str.contains("Open Offer")
             & ~raw["t"].str.contains(DEBT)].copy()
    bb["stage"] = [bb_stage(t, s) for t, s in zip(bb["t"], bb["sub"])]
    bb = bb.sort_values(["isin", "ts"])
    bb["ep"] = episodes(bb, 150).values
    print(bb["stage"].value_counts().to_string())

    eps = []
    for ep, g in bb.groupby("ep"):
        g = g.sort_values("ts")
        firsts = g.groupby("stage")["ts"].min()
        news = g[~g["stage"].isin(["daily", "close", "other", "dropped"])]
        if news.empty:  # episode seen only through daily reports or closure: start unknown
            continue
        txt = " ".join(g["t"])
        is_tender = bool(firsts.index.isin(["record", "lof", "dlof"]).any()
                         or re.search(r"tender (offer|route)", txt))
        is_om = bool("daily" in firsts.index or re.search(r"open market|stock exchange (mechanism|"
                                                          r"route)", txt))
        rec_day = None
        if "record" in firsts.index:
            for t, d in zip(g.loc[g["stage"] == "record", "t"], g.loc[g["stage"] == "record", "day"]):
                rec_day = parse_date(t, d)
                if rec_day:
                    break
        first = news.iloc[0]
        eps.append({
            "ep": ep, "isin": first["isin"], "symbol": g["symbol"].dropna().iloc[0]
            if g["symbol"].notna().any() else None,
            "first_ts": first["ts"], "first_stage": first["stage"],
            "notice_ts": firsts.get("notice"), "approval_ts": firsts.get("approval"),
            "pa_ts": firsts.get("pa"), "record_ann_ts": firsts.get("record"),
            "record_day": rec_day, "lof_ts": firsts.get("lof"), "open_ts": firsts.get("open"),
            "close_ts": firsts.get("close"), "dropped": "dropped" in firsts.index,
            "bb_type": "tender" if is_tender and not is_om else
            "open market" if is_om and not is_tender else
            "both/unclear" if is_om else "unknown",
            "n_daily": int((g["stage"] == "daily").sum()),
            "price": first_price(g.loc[g["stage"] != "daily", "t"]),
            "n_rows": len(g),
        })
    ebb = pd.DataFrame(eps)
    # NSE corporate actions carry the buyback ex-date (= record date under T+1) for tender
    # offers: prefer it to the date parsed from the record-date intimation
    ca = st.con.execute("""SELECT isin, ex_date FROM corporate_actions
                           WHERE action_type = 'buyback'""").df()
    ca["ex_date"] = pd.to_datetime(ca["ex_date"]).dt.date
    exd = []
    for r in ebb.itertuples():
        d0 = r.first_ts.date()
        m = ca[(ca["isin"] == r.isin) & (ca["ex_date"] >= d0)
               & (ca["ex_date"] <= d0 + timedelta(days=200))]
        exd.append(m["ex_date"].min() if len(m) else None)
    ebb["nse_ex_date"] = exd
    ebb["record_day"] = ebb["nse_ex_date"].where(ebb["nse_ex_date"].notna(), ebb["record_day"])
    ebb.loc[ebb["nse_ex_date"].notna() & (ebb["bb_type"] == "unknown"), "bb_type"] = "tender"
    print("NSE buyback ex-dates matched", ebb["nse_ex_date"].notna().sum(), "of", len(ca))
    print("buyback episodes", len(ebb))
    print(ebb["bb_type"].value_counts().to_string())
    print(ebb["first_stage"].value_counts().to_string())
    print("with price", ebb["price"].notna().sum(), "record day parsed", ebb["record_day"].notna().sum(),
          "of", ebb["record_ann_ts"].notna().sum())

    # ---------------- open offers ----------------
    oo = raw[raw["sub"].str.contains("Open Offer") | raw["t"].str.contains("open offer")].copy()
    oo = oo[~oo["t"].str.contains(r"buy.?back")]
    oo["stage"] = oo["t"].map(oo_stage)
    oo = oo.sort_values(["isin", "ts"])
    oo["ep"] = episodes(oo, 180).values
    eps = []
    for ep, g in oo.groupby("ep"):
        g = g.sort_values("ts")
        firsts = g.groupby("stage")["ts"].min()
        txt = " ".join(g["t"])
        eps.append({
            "ep": ep, "isin": g["isin"].iloc[0],
            "symbol": g["symbol"].dropna().iloc[0] if g["symbol"].notna().any() else None,
            "first_ts": g["ts"].iloc[0], "first_stage": g["stage"].iloc[0],
            "pa_ts": firsts.get("pa"), "dps_ts": firsts.get("dps"), "open_ts": firsts.get("open"),
            "post_ts": firsts.get("post"), "withdrawn": "withdrawn" in firsts.index,
            "reg": oo_reg(txt), "price": first_price(g["t"]), "n_rows": len(g),
        })
    eoo = pd.DataFrame(eps)
    print("open-offer episodes", len(eoo))
    print(eoo["reg"].value_counts().to_string())
    print(eoo["first_stage"].value_counts().to_string())

    # ---------------- stage events ----------------
    rows = []

    def add(kind, ep, ts, extra):
        if ts is None or pd.isna(ts):
            return
        rows.append({"kind": kind, "ep_key": f"{kind[:2]}{ep['ep']}", "isin": ep["isin"],
                     "symbol": ep["symbol"], "ts": ts, **extra})

    for ep in ebb.to_dict("records"):
        ex = {"bb_type": ep["bb_type"], "first_stage": ep["first_stage"], "price": ep["price"],
              "record_day": ep["record_day"]}
        add("bb_first", ep, ep["first_ts"], ex)
        n, a = ep["notice_ts"], ep["approval_ts"]
        if n is not None and not pd.isna(n) and (a is None or pd.isna(a) or n.date() < a.date()):
            add("bb_notice", ep, n, ex)
            if a is not None and not pd.isna(a):
                add("bb_approval", ep, a, ex)
        add("bb_record", ep, ep["record_ann_ts"], ex)
        add("bb_close", ep, ep["close_ts"], ex)
    for ep in eoo.to_dict("records"):
        ex = {"reg": ep["reg"], "price": ep["price"], "first_stage": ep["first_stage"]}
        add("oo_pa", ep, ep["first_ts"], ex)
        add("oo_open", ep, ep["open_ts"], ex)
        add("oo_post", ep, ep["post_ts"], ex)
    ev = pd.DataFrame(rows)
    ev["event_id"] = [f"b{i}" for i in range(len(ev))]
    ev["ts"] = pd.to_datetime(ev["ts"])
    print(ev["kind"].value_counts().to_string())

    parts, n_drop = [], 0
    for yr, chunk in ev.groupby(ev["ts"].dt.year):
        res = event_study(st, chunk[["event_id", "isin", "symbol", "ts"]],
                          horizons=(1, 5, 10, 20, 40, 60), ts_col="ts")
        parts.append(res.events)
        n_drop += len(res.dropped)
        print(yr, "measured", len(res.events), "dropped", len(res.dropped), flush=True)
        del res
        gc.collect()
    table = pd.concat(parts, ignore_index=True)
    print("measured", len(table), "dropped (mostly BSE-only stocks)", n_drop)

table = table.merge(ev.drop(columns=["symbol", "isin", "ts"]), on="event_id", how="left")
table["t0"] = pd.to_datetime(table["t0"])
table["year"] = table["t0"].dt.year
ebb.to_parquet(f"{out_dir}/episodes_bb.parquet")
eoo.to_parquet(f"{out_dir}/episodes_oo.parquet")
table.to_parquet(f"{out_dir}/events.parquet")
print("saved", len(table), "events")
