"""Corporate actions (splits, bonuses, rights, dividends, buybacks, demergers) ->
`corporate_actions`.

Source: NSE's corporate-actions JSON API, queried by month for the mainboard and for SME:
  https://www.nseindia.com/api/corporates-corporateActions?index={equities|sme}
      &from_date=DD-MM-YYYY&to_date=DD-MM-YYYY

adj_factor follows the store schema (multiply prices before ex_date by it):
- split / consolidation "From Rs A To Rs B": B / A          (10 -> 2 gives 0.2)
- bonus "A:B" (A new shares for every B held): B / (A + B)  (1:1 gives 0.5)
- rights "A:B @ Premium Rs P": theoretical ex-rights price / cum-rights close, computed once
  the close before ex_date is in prices_daily; NULL until then
- dividends, buybacks, demergers: NULL (amount kept for dividends)

ISINs: Indian splits usually issue a new ISIN, so pre-split bars carry the old one. Since
Store.prices(adjusted=True) joins on ISIN, `link_isins` copies every action onto each older
ISIN that traded under the same symbol before the ex-date.
"""

from __future__ import annotations

import json
import re
from datetime import date, time, timedelta

import pandas as pd

from alphaprint.core.timeutil import at_ist
from alphaprint.engine.market.common import NSE_WWW, clean_text, month_chunks, num, one, parse_date

SRC = "nse_corporate_actions"
_EVENING = time(20, 0)  # announcement time unknown: evening of the broadcast date
INDEXES = ("equities", "sme")
EQUITY_SERIES = {"EQ", "BE", "BZ", "SM", "ST", "SZ", "IV", "RR", "E1", "X1"}

_RS = r"(?:Rs\.?|Re\.?|INR)\s*"
SPLIT_RE = re.compile(rf"(?:split|sub-?division|consolidat).*?from\s*{_RS}([\d.]+).*?to\s*"
                      rf"{_RS}([\d.]+)", re.IGNORECASE)
BONUS_RE = re.compile(r"bonus\s*(\d+)\s*:\s*(\d+)", re.IGNORECASE)
RIGHTS_RE = re.compile(r"rights\s*(\d+)\s*:\s*(\d+)(?:.*?premium\s*" + _RS + r"([\d.]+))?",
                       re.IGNORECASE)
DIVIDEND_RE = re.compile(rf"(dividend|distribution)[^0-9]*?{_RS}([\d.]+)", re.IGNORECASE)


def url(index: str, start: date, end: date) -> str:
    return (f"{NSE_WWW}/api/corporates-corporateActions?index={index}"
            f"&from_date={start:%d-%m-%Y}&to_date={end:%d-%m-%Y}")


def classify(subject: str) -> list[dict]:
    """One NSE subject line -> zero or more {action_type, adj_factor, amount, ratio} dicts.
    A subject can carry several actions ("Bonus 1:1 / Face Value Split ...")."""
    s = clean_text(subject)
    out: list[dict] = []
    if m := SPLIT_RE.search(s):
        a, b = float(m.group(1)), float(m.group(2))
        if a > 0 and b > 0 and a != b:
            out.append({"action_type": "split", "adj_factor": b / a, "amount": None,
                        "ratio": f"{m.group(1)}->{m.group(2)}"})
    if m := BONUS_RE.search(s):
        a, b = int(m.group(1)), int(m.group(2))
        if a > 0 and b > 0:
            out.append({"action_type": "bonus", "adj_factor": b / (a + b), "amount": None,
                        "ratio": f"{a}:{b}"})
    if m := RIGHTS_RE.search(s):
        out.append({"action_type": "rights", "adj_factor": None,
                    "amount": num(m.group(3)) if m.group(3) else None,
                    "ratio": f"{m.group(1)}:{m.group(2)}"})
    if re.search(r"buy\s*-?back", s, re.IGNORECASE):
        out.append({"action_type": "buyback", "adj_factor": None, "amount": None, "ratio": None})
    if re.search(r"demerger|scheme of arrangement", s, re.IGNORECASE):
        out.append({"action_type": "other", "adj_factor": None, "amount": None,
                    "ratio": "demerger"})
    elif re.search(r"amalgamation|merger", s, re.IGNORECASE):
        out.append({"action_type": "merger", "adj_factor": None, "amount": None, "ratio": None})
    if re.search(r"capital reduction", s, re.IGNORECASE):
        out.append({"action_type": "other", "adj_factor": None, "amount": None,
                    "ratio": "capital_reduction"})
    divs = list(DIVIDEND_RE.finditer(s))
    if divs and divs[0].group(1).lower() == "distribution":
        divs = divs[:1]  # a unit distribution lists its parts after the total
    for m in divs:
        out.append({"action_type": "dividend", "adj_factor": None, "amount": float(m.group(2)),
                    "ratio": None})
    return out


def _valid_isin(value: str) -> bool:
    return len(value) == 12 and value[:2] == "IN"


def parse_actions(raw: bytes, source_url: str | None = None) -> pd.DataFrame:
    """API JSON list -> corporate_actions rows (one per isin, ex_date, action_type)."""
    data = json.loads(raw)
    rows = []
    for r in data if isinstance(data, list) else data.get("data", []):
        series = (r.get("series") or "").strip()
        if series and series not in EQUITY_SERIES:
            continue
        ex = parse_date(r.get("exDate"))
        isin = (r.get("isin") or "").strip()
        symbol = (r.get("symbol") or "").strip()
        if ex is None or not (isin or symbol):
            continue
        if not _valid_isin(isin):  # the SME feed puts a scrip code here: resolve by symbol
            isin = f"?{symbol}"
        subject = clean_text(r.get("subject"))
        broadcast = parse_date(r.get("caBroadcastDate"))
        public = at_ist(broadcast, _EVENING) if broadcast else at_ist(ex - timedelta(days=1),
                                                                       _EVENING)
        for act in classify(subject):
            rows.append({
                "isin": isin, "symbol": symbol, "ex_date": ex,
                "action_type": act["action_type"], "adj_factor": act["adj_factor"],
                "amount": act["amount"], "description": subject, "first_public_at": public,
                "source_url": source_url, "face_value": num(r.get("faceVal")),
                "ratio": act["ratio"],
            })
    df = pd.DataFrame(rows)
    if df.empty:
        return df
    # Two dividends on one ex-date (final + special) share the primary key: add them up.
    agg = df.groupby(["isin", "ex_date", "action_type"], as_index=False).agg(
        symbol=("symbol", "first"), adj_factor=("adj_factor", _product_or_none),
        amount=("amount", lambda s: s.sum(min_count=1)),
        description=("description", lambda s: " | ".join(dict.fromkeys(s))),
        first_public_at=("first_public_at", "min"), source_url=("source_url", "first"),
        face_value=("face_value", "first"), ratio=("ratio", "first"))
    return agg


def resolve_isins(df: pd.DataFrame, store) -> pd.DataFrame:
    """Replace '?SYMBOL' placeholders with the ISIN the symbol traded under before ex_date
    (or the securities master's ISIN). Rows that stay unresolved are dropped."""
    todo = df["isin"].str.startswith("?")
    if not todo.any():
        return df
    out = df.copy()
    for i in out.index[todo]:
        sym, ex = out.at[i, "symbol"], out.at[i, "ex_date"]
        hit = one(
            store.con, "SELECT isin FROM prices_daily WHERE symbol = ? AND isin IS NOT NULL "
            "ORDER BY (trade_date < ?) DESC, abs(date_diff('day', trade_date, ?)) LIMIT 1",
            [sym, ex, ex]) or one(
            store.con, "SELECT isin FROM securities WHERE symbol = ? LIMIT 1", [sym])
        out.at[i, "isin"] = hit[0] if hit else None
    return out.dropna(subset=["isin"])


def _product_or_none(s: pd.Series) -> float | None:
    vals = s.dropna()
    if vals.empty:
        return None
    out = 1.0
    for v in dict.fromkeys(vals):  # the same factor repeated is one action, not two
        out *= v
    return out


def rights_factor(ratio: str, premium: float | None, face_value: float | None,
                  cum_close: float) -> float | None:
    """TERP / cum close for 'A:B' (A new for every B held) at face value + premium."""
    try:
        a, b = (int(x) for x in ratio.split(":"))
    except (ValueError, AttributeError):
        return None
    if premium is None or face_value is None or cum_close <= 0 or a <= 0 or b <= 0:
        return None
    issue = face_value + premium
    if issue >= cum_close:
        return 1.0  # out-of-the-money rights do not move the price mechanically
    terp = (b * cum_close + a * issue) / (a + b)
    return terp / cum_close


def fill_rights_factors(store) -> int:
    """Compute adj_factor for rights issues whose cum-rights close is now loaded."""
    con = store.con
    todo = con.execute("""
        SELECT ca.isin, ca.ex_date, ca.description, ca.amount,
               (SELECT p.close FROM prices_daily p WHERE p.isin = ca.isin
                  AND p.trade_date < ca.ex_date ORDER BY p.trade_date DESC LIMIT 1) AS cum_close,
               (SELECT s.face_value FROM securities s WHERE s.isin = ca.isin) AS fv
        FROM corporate_actions ca
        WHERE ca.action_type = 'rights' AND ca.adj_factor IS NULL""").fetchall()
    n = 0
    for isin, ex, desc, premium, cum_close, fv in todo:
        m = RIGHTS_RE.search(desc or "")
        if not m or cum_close is None:
            continue
        f = rights_factor(f"{m.group(1)}:{m.group(2)}", premium, fv, cum_close)
        if f is not None:
            con.execute("UPDATE corporate_actions SET adj_factor = ? WHERE isin = ? AND "
                        "ex_date = ? AND action_type = 'rights'", [f, isin, ex])
            n += 1
    return n


def link_isins(store) -> int:
    """Copy each action onto older ISINs of the same symbol (ISIN changes at splits)."""
    before = one(store.con, "SELECT count(*) FROM corporate_actions")[0]
    store.con.execute("""
        INSERT OR IGNORE INTO corporate_actions
        SELECT DISTINCT p.isin, ca.symbol, ca.ex_date, ca.action_type, ca.adj_factor, ca.amount,
               ca.description, ca.first_public_at, ca.source_url
        FROM corporate_actions ca
        JOIN prices_daily p ON p.symbol = ca.symbol AND p.exchange = 'NSE'
             AND p.trade_date < ca.ex_date AND p.isin IS NOT NULL AND p.isin <> ca.isin
        WHERE ca.adj_factor IS NOT NULL
    """)
    return one(store.con, "SELECT count(*) FROM corporate_actions")[0] - before


def collect_range(start: date, end: date, store_path=None, offline: bool = False,
                  force: bool = False, fetcher=None) -> dict[str, int]:
    from alphaprint.core.http import Fetcher
    from alphaprint.core.timeutil import now_ist
    from alphaprint.engine.market.common import (
        RawCache,
        done_keys,
        fetch_raw,
        open_store,
        write_log,
    )

    today = now_ist().date()
    with open_store(store_path) as s:
        done = done_keys(s, SRC)
    cache = RawCache(SRC)
    fetcher = None if offline else (fetcher or Fetcher())
    stats = {"chunks": 0, "actions": 0, "linked": 0, "rights_filled": 0}
    frames, log = [], []
    for index in INDEXES:
        for a, b in month_chunks(start, end):
            key = f"{index}_{a:%Y%m%d}_{b:%Y%m%d}"
            final = b < today - timedelta(days=7)
            if offline and cache.get(key) is None:
                continue
            if key in done and final and not force:
                continue  # loaded on an earlier run
            res = fetch_raw(fetcher, SRC, key, url(index, a, b), "json", cache, log,
                            refresh=not final and not offline)
            stats["chunks"] += 1
            if res.content:
                frames.append(parse_actions(res.content, res.url))
    with open_store(store_path) as s:
        df = pd.concat([f for f in frames if not f.empty], ignore_index=True) if frames else None
        if df is not None and not df.empty:
            df = resolve_isins(df, s)
            stats["actions"] = s.upsert_corporate_actions(df)
        stats["rights_filled"] = fill_rights_factors(s)
        stats["linked"] = link_isins(s)
        write_log(s, log)
    return stats
