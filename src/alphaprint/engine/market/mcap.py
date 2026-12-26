"""Shares outstanding and market cap per security -> `mkt_market_cap`.

Source: the daily press zip, member MCAP{DDMMYYYY}.csv ("Issue Size" = shares issued,
"Market Cap(Rs.)"): https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR{DDMMYY}.zip
History is sampled on the first session of each month (shares change rarely); `daily` adds
the latest session. Market cap on any date = close x shares from the latest sample.

The press zip carries no MCAP member before 1 Feb 2024. For 2020 to Jan 2024 we use NSE's
market-cap ranking files ("all companies", one per 31 Dec and 31 Mar) listed on
https://www.nseindia.com/regulations/listing-compliance/nse-market-capitalisation-all-companies
They give market cap only (rupees in 2019-2020, lakhs later), so shares = market cap / close on
that session (`source = 'nse_mcap_list'`). Each monthly sample before Feb 2024 then carries the
latest earlier list's shares forward, following NSE symbol changes and scaling by splits and
bonuses with ex-date in between (`source = 'nse_mcap_list_carried'`). Fresh issues (rights,
QIPs, preferential allotments, ESOPs) between two lists are not seen, and stocks listed after a
list have no row until the next one. PIT: a carried row only uses a list dated before it.
"""

from __future__ import annotations

import io
import re
from datetime import date, timedelta

import pandas as pd

from alphaprint.engine.market.common import NSE_ARCHIVES, unzip_all
from alphaprint.engine.market.xlsx import read_xlsx

SRC = "nse_pr_zip"
LIST_SRC = "nse_mcap_list"
CARRIED = "nse_mcap_list_carried"
LIST_BASE = f"{NSE_ARCHIVES}/web/sites/default/files/inline-files"
# list date -> file name (NSE's names are irregular, so they are spelled out)
LIST_FILES = {
    date(2019, 12, 31): "MCAP31122019_0.xlsx",
    date(2020, 3, 31): "MCAP_31032020_2.xlsx",
    date(2020, 12, 31): "MCAP31122020_1.xlsx",
    date(2021, 3, 31): "MCAP31032021_2.xlsx",
    date(2021, 12, 31): "MCAP31122021_1.xlsx",
    date(2022, 3, 31): "MCAP31032022_1.xlsx",
    date(2022, 12, 31): "MCAP31122022_3.xlsx",
    date(2023, 3, 31): "MCAP31032023_0.xlsx",
    date(2023, 12, 31): "MCAP31122023_0.xlsx",
    date(2024, 3, 28): "MCAP28032024.xlsx",
}
LIST_END = date(2024, 4, 1)  # lists are only needed before the press zip's MCAP member
STALE_DAYS = 30  # a close older than this before the date is not used
SERIES_RANK = "CASE series WHEN 'EQ' THEN 0 WHEN 'BE' THEN 1 WHEN 'BZ' THEN 2 " \
              "WHEN 'SM' THEN 3 WHEN 'ST' THEN 4 WHEN 'SZ' THEN 5 ELSE 9 END"
SCHEMA = """
CREATE TABLE IF NOT EXISTS mkt_market_cap (
    trade_date DATE NOT NULL,
    symbol VARCHAR NOT NULL,
    series VARCHAR NOT NULL,
    isin VARCHAR,
    shares BIGINT,              -- "Issue Size"
    close DOUBLE,
    market_cap DOUBLE,          -- rupees
    market_cap_cr DOUBLE,
    face_value DOUBLE,
    category VARCHAR,           -- Listed, Suspended, ...
    source VARCHAR,             -- nse_pr_zip | nse_mcap_list | nse_mcap_list_carried
    PRIMARY KEY (trade_date, symbol, series)
);
"""


def ensure_schema(con) -> None:
    con.execute(SCHEMA)
    con.execute("ALTER TABLE mkt_market_cap ADD COLUMN IF NOT EXISTS source VARCHAR")
    con.execute(f"UPDATE mkt_market_cap SET source = '{SRC}' WHERE source IS NULL")


def url(d: date) -> str:
    return f"{NSE_ARCHIVES}/archives/equities/bhavcopy/pr/PR{d:%d%m%y}.zip"


def parse_mcap(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), dtype=str, keep_default_na=False)
    df.columns = [c.strip() for c in df.columns]
    df = df.apply(lambda s: s.str.strip())

    def number(col: str) -> pd.Series:
        return pd.to_numeric(df[col].str.replace(",", "", regex=False), errors="coerce")

    out = pd.DataFrame({
        "trade_date": pd.to_datetime(df["Trade Date"], format="%d %b %Y").dt.date,
        "symbol": df["Symbol"], "series": df["Series"],
        "shares": number("Issue Size").round().astype("Int64"),
        "close": number("Close Price/Paid up value(Rs.)"),
        "market_cap": number("Market Cap(Rs.)"),
        "face_value": number("Face Value(Rs.)"), "category": df["Category"],
    })
    out["market_cap_cr"] = out["market_cap"] / 1e7
    out["source"] = SRC
    return out[out["symbol"] != ""].reset_index(drop=True)


def parse_pr_zip(content: bytes) -> pd.DataFrame:
    members = unzip_all(content)
    name = next((n for n in members if n.upper().startswith("MCAP")), None)
    if name is None:
        return pd.DataFrame()
    return parse_mcap(members[name])


def sample_dates(store, start: date, end: date) -> list[date]:
    """First loaded session of each month; weekdays stand in where prices are not loaded."""
    rows = store.con.execute(
        "SELECT min(trade_date) FROM prices_daily WHERE series <> 'IDX' AND trade_date "
        "BETWEEN ? AND ? GROUP BY date_trunc('month', trade_date) ORDER BY 1",
        [start, end]).fetchall()
    have = {(d.year, d.month): d for (d,) in rows}
    out, d = [], date(start.year, start.month, 1)
    while d <= end:
        if (d.year, d.month) in have:
            out.append(have[(d.year, d.month)])
        else:
            first = d
            while first.weekday() >= 5:
                first += timedelta(days=1)
            out.append(first)
        d = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return out


# -- market-cap ranking lists (2019-12 to 2024-03) -------------------------------------------
def list_url(d: date) -> str:
    return f"{LIST_BASE}/{LIST_FILES[d]}"


def _unit(header: str, values: list[float]) -> float:
    """Rupees per unit of the market-cap column: from the header when it says, else from the
    size of the largest company (rupees ~1e13, lakhs ~1e8, crores ~1e6)."""
    h = header.lower()
    if "lakh" in h:
        return 1e5
    if "crore" in h or re.search(r"\bcr\b", h):
        return 1e7
    top = max(values, default=0.0)
    return 1.0 if top > 1e11 else 1e5 if top > 1e7 else 1e7


def parse_mcap_list(content: bytes) -> pd.DataFrame:
    """NSE's market-cap ranking xlsx -> (symbol, market_cap in rupees). Rows without a number
    ("*Not available for trading ...") and the notes under the table are dropped."""
    for rows in read_xlsx(content).values():
        hdr = next((i for i, r in enumerate(rows[:20])
                    if any(c.strip().lower() == "symbol" for c in r)), None)
        if hdr is None:
            continue
        head = [c.strip().lower() for c in rows[hdr]]
        isym = head.index("symbol")
        icap = next(i for i, c in enumerate(head) if "market cap" in c)
        recs = []
        for r in rows[hdr + 1:]:
            if len(r) <= max(isym, icap):
                continue
            try:
                cap = float(r[icap].replace(",", "").strip())
            except ValueError:
                continue
            sym = r[isym].strip().upper()
            if sym and cap > 0:
                recs.append((sym, cap))
        unit = _unit(rows[hdr][icap], [c for _, c in recs])
        df = pd.DataFrame(recs, columns=["symbol", "market_cap"]).drop_duplicates("symbol")
        df["market_cap"] *= unit
        return df.reset_index(drop=True)
    raise ValueError("no sheet with a Symbol column")


def _closes(con, d: date) -> pd.DataFrame:
    """Latest close per symbol on or before d (within STALE_DAYS), main series first."""
    rows = con.execute(f"""
        SELECT symbol, series, isin, close FROM (
            SELECT symbol, series, isin, close, row_number() OVER (
                PARTITION BY symbol ORDER BY trade_date DESC, {SERIES_RANK}) AS rn
            FROM prices_daily
            WHERE series <> 'IDX' AND close > 0
              AND trade_date BETWEEN ?::DATE - {STALE_DAYS} AND ?)
        WHERE rn = 1""", [d, d]).fetchall()
    return pd.DataFrame(rows, columns=["symbol", "series", "isin", "close"])


def _session(con, d: date) -> date | None:
    rows = con.execute("SELECT max(trade_date) FROM prices_daily WHERE series <> 'IDX' "
                       "AND trade_date <= ? AND trade_date > ?::DATE - 10", [d, d]).fetchall()
    return rows[0][0] if rows else None


def _next_prev_closes(con, d: date) -> pd.DataFrame:
    """Closes on d read from the next session's prev_close: the Dec 2019 list predates the
    first loaded price (1 Jan 2020)."""
    rows = con.execute(f"""
        SELECT symbol, series, isin, prev_close FROM (
            SELECT symbol, series, isin, prev_close, row_number() OVER (
                PARTITION BY symbol ORDER BY {SERIES_RANK}) AS rn
            FROM prices_daily
            WHERE series <> 'IDX' AND prev_close > 0 AND trade_date = (
                SELECT min(trade_date) FROM prices_daily WHERE series <> 'IDX'
                AND trade_date > ? AND trade_date <= ?::DATE + 7))
        WHERE rn = 1""", [d, d]).fetchall()
    return pd.DataFrame(rows, columns=["symbol", "series", "isin", "close"])


def list_rows(con, lst: pd.DataFrame, list_date: date) -> pd.DataFrame:
    """List market caps -> mkt_market_cap rows on the list's session: shares = cap / close."""
    if lst.empty:
        return pd.DataFrame()
    session = _session(con, list_date)
    if session is not None:
        closes = _closes(con, session)
    else:
        session, closes = list_date, _next_prev_closes(con, list_date)
    if closes.empty:
        return pd.DataFrame()
    df = lst.merge(closes, on="symbol", how="inner")
    df["shares"] = (df["market_cap"] / df["close"]).round().astype("Int64")
    df["trade_date"] = session
    df["market_cap_cr"] = df["market_cap"] / 1e7
    df["face_value"] = None
    df["category"] = "Listed"
    df["source"] = LIST_SRC
    return df[df["shares"] > 0].reset_index(drop=True)


def _table_exists(con, name: str) -> bool:
    return bool(con.execute("SELECT 1 FROM information_schema.tables WHERE table_name = ?",
                            [name]).fetchall())


def carry_forward(snap: pd.DataFrame, closes: pd.DataFrame, actions: pd.DataFrame,
                  changes: pd.DataFrame, d: date) -> pd.DataFrame:
    """Shares from one list (`snap`: symbol, shares, trade_date) carried to date d.

    `actions`: symbol, ex_date, action_type, adj_factor for splits and bonuses (price factor: 0.2 for a
    10 -> 2 split, so shares grow by 1 / 0.2). `changes`: old_symbol, new_symbol,
    effective_date. `closes`: symbol, series, isin, close on d."""
    if snap.empty:
        return pd.DataFrame()
    since = snap["trade_date"].iloc[0]
    chg = changes[(changes["effective_date"] > since) & (changes["effective_date"] <= d)]
    renames = dict(zip(chg.sort_values("effective_date")["old_symbol"],
                       chg.sort_values("effective_date")["new_symbol"], strict=True))
    acts = actions[(actions["ex_date"] > since) & (actions["ex_date"] <= d)
                   & (actions["adj_factor"] > 0)]
    by_symbol: dict[str, list[tuple]] = {}
    for a in acts.itertuples(index=False):
        by_symbol.setdefault(a.symbol, []).append(
            (a.ex_date, a.action_type, round(a.adj_factor, 8)))
    recs = []
    for sym, shares in zip(snap["symbol"], snap["shares"], strict=True):
        chain, cur = [sym], sym
        while cur in renames and renames[cur] not in chain:
            cur = renames[cur]
            chain.append(cur)
        seen = {x for s in chain for x in by_symbol.get(s, [])}  # one action, many ISINs
        factor = 1.0
        for *_, f in seen:
            factor /= f
        recs.append((cur, round(float(shares) * factor)))
    out = pd.DataFrame(recs, columns=["symbol", "shares"]).drop_duplicates("symbol", keep="last")
    out = out.merge(closes, on="symbol", how="inner")
    out["shares"] = out["shares"].astype("Int64")
    out["trade_date"] = d
    out["market_cap"] = out["shares"].astype(float) * out["close"]
    out["market_cap_cr"] = out["market_cap"] / 1e7
    out["face_value"] = None
    out["category"] = None
    out["source"] = CARRIED
    return out.reset_index(drop=True)


def collect_lists(store_path=None, fetcher=None, offline: bool = False) -> dict[str, int]:
    """Fetch (once; later runs read the raw cache) and load every market-cap list."""
    from alphaprint.engine.market.common import (
        PARSE_ERRORS,
        RawCache,
        fetch_raw,
        open_store,
        write_log,
    )

    cache = RawCache(LIST_SRC)
    stats = {"list_files": 0, "list_rows": 0}
    for d in sorted(LIST_FILES):
        key = f"MCAP_{d:%Y-%m-%d}"
        if offline and cache.get(key) is None:
            continue
        log: list[dict] = []
        res = fetch_raw(fetcher, LIST_SRC, key, list_url(d), "xlsx", cache, log)
        try:
            lst = parse_mcap_list(res.content) if res.content else pd.DataFrame()
        except PARSE_ERRORS as exc:
            lst = pd.DataFrame()
            for e in log:
                e["status"], e["error"] = "parse_error", repr(exc)[:500]
        with open_store(store_path) as s:
            ensure_schema(s.con)
            df = list_rows(s.con, lst, d) if not lst.empty else pd.DataFrame()
            if not df.empty:
                s.con.register("_ml", df)
                s.con.execute("INSERT OR IGNORE INTO mkt_market_cap BY NAME SELECT * FROM _ml")
                s.con.unregister("_ml")
            for e in log:
                e["rows"] = len(df)
            write_log(s, log)
        stats["list_files"] += res.content is not None
        stats["list_rows"] += len(df)
    return stats


def carry_range(start: date, end: date, store_path=None) -> dict[str, int]:
    """Carried rows for every monthly sample in [start, end] that has no press-zip rows."""
    from alphaprint.engine.market.common import open_store

    stats = {"carried_dates": 0, "carried_rows": 0}
    with open_store(store_path) as s:
        ensure_schema(s.con)
        snaps = pd.DataFrame(s.con.execute(
            "SELECT trade_date, symbol, shares FROM mkt_market_cap WHERE source = ?",
            [LIST_SRC]).fetchall(), columns=["trade_date", "symbol", "shares"])
        if snaps.empty:
            return stats
        pr_dates = {r[0] for r in s.con.execute(
            "SELECT DISTINCT trade_date FROM mkt_market_cap WHERE source = ?", [SRC]).fetchall()}
        actions = pd.DataFrame(s.con.execute(
            "SELECT DISTINCT symbol, ex_date, action_type, adj_factor FROM corporate_actions "
            "WHERE action_type IN ('split', 'bonus') AND adj_factor > 0").fetchall(),
            columns=["symbol", "ex_date", "action_type", "adj_factor"])
        changes = pd.DataFrame(s.con.execute(
            "SELECT old_symbol, new_symbol, effective_date FROM mkt_symbol_changes"
        ).fetchall() if _table_exists(s.con, "mkt_symbol_changes") else [],
            columns=["old_symbol", "new_symbol", "effective_date"])
        dates = [d for d in sample_dates(s, start, min(end, LIST_END))
                 if d not in pr_dates and d < LIST_END]
    list_dates = sorted(set(snaps["trade_date"]))
    for d in dates:
        prior = [x for x in list_dates if x < d]
        if not prior:
            continue
        snap = snaps[snaps["trade_date"] == prior[-1]]
        with open_store(store_path) as s:
            df = carry_forward(snap, _closes(s.con, d), actions, changes, d)
            s.con.execute("DELETE FROM mkt_market_cap WHERE trade_date = ? AND source = ?",
                          [d, CARRIED])
            if not df.empty:
                s.con.register("_mc", df)
                s.con.execute("INSERT OR IGNORE INTO mkt_market_cap BY NAME SELECT * FROM _mc")
                s.con.unregister("_mc")
        stats["carried_dates"] += 1
        stats["carried_rows"] += len(df)
    return stats


def collect_range(start: date, end: date, store_path=None, offline: bool = False,
                  force: bool = False, fetcher=None, extra_dates: list[date] | None = None
                  ) -> dict[str, int]:
    from alphaprint.core.http import Fetcher
    from alphaprint.engine.market.common import (
        PARSE_ERRORS,
        RawCache,
        done_keys,
        fetch_raw,
        open_store,
        write_log,
    )

    with open_store(store_path) as s:
        ensure_schema(s.con)
        done = done_keys(s, SRC)
        dates = sample_dates(s, start, end) + list(extra_dates or [])
    cache = RawCache(SRC)
    fetcher = None if offline else (fetcher or Fetcher())
    stats = {"files": 0, "rows": 0, "missing": 0}
    if start < LIST_END:
        stats |= collect_lists(store_path, fetcher, offline)
    for d in sorted(set(dates)):
        key = f"PR_{d:%Y-%m-%d}"
        if offline and cache.get(key) is None:
            continue
        if key in done and not force:
            continue
        log: list[dict] = []
        res = fetch_raw(fetcher, SRC, key, url(d), "zip", cache, log)
        try:
            df = parse_pr_zip(res.content) if res.content else pd.DataFrame()
        except PARSE_ERRORS as exc:
            df = pd.DataFrame()
            for e in log:
                e["status"], e["error"] = "parse_error", repr(exc)[:500]
        with open_store(store_path) as s:
            ensure_schema(s.con)
            n = 0
            if not df.empty:
                df = df.merge(pd.DataFrame(s.con.execute(
                    "SELECT symbol, series, isin FROM prices_daily WHERE trade_date = ?",
                    [d]).fetchall(), columns=["symbol", "series", "isin"]),
                    on=["symbol", "series"], how="left")
                s.con.register("_mc", df)
                s.con.execute("INSERT OR REPLACE INTO mkt_market_cap BY NAME SELECT * FROM _mc")
                s.con.unregister("_mc")
                n = len(df)
            for e in log:
                e["rows"] = n
            write_log(s, log)
        stats["files"] += 1
        stats["rows"] += n
        stats["missing"] += res.content is None
    if start < LIST_END:
        stats |= carry_range(start, end, store_path)
    return stats
