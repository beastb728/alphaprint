"""Securities master and symbol history.

Sources (nsearchives.nseindia.com, current snapshots only, fetched daily):
- /content/equities/EQUITY_L.csv              mainboard listed equities
- /emerge/corporates/content/SME_EQUITY_L.csv  NSE Emerge (SME) listed equities
- /content/equities/symbolchange.csv           every symbol change since the 1990s
- /content/equities/namechange.csv             company name changes

The lists hold only securities listed today. Securities that delisted are recovered from
`prices_daily` (every ISIN that ever traded since 2020) with `delisted_on` set to the last
trading date seen. `symbol_history` is built from prices_daily (each isin + symbol pair with
its first and last trading date) and extended with symbolchange.csv for older names.
"""

from __future__ import annotations

import io
from datetime import date, timedelta

import pandas as pd

from alphaprint.engine.market.common import NSE_ARCHIVES, clean_text, one, parse_date

SRC = "nse_securities"
URLS = {
    "EQUITY_L": f"{NSE_ARCHIVES}/content/equities/EQUITY_L.csv",
    "SME_EQUITY_L": f"{NSE_ARCHIVES}/emerge/corporates/content/SME_EQUITY_L.csv",
    "symbolchange": f"{NSE_ARCHIVES}/content/equities/symbolchange.csv",
    "namechange": f"{NSE_ARCHIVES}/content/equities/namechange.csv",
}
DELIST_GAP_DAYS = 30  # no bar for this many days before the latest loaded date -> delisted

_MKT_SCHEMA = """
CREATE TABLE IF NOT EXISTS mkt_symbol_changes (
    old_symbol VARCHAR NOT NULL,
    new_symbol VARCHAR NOT NULL,
    effective_date DATE NOT NULL,
    company VARCHAR,
    PRIMARY KEY (old_symbol, new_symbol, effective_date)
);
CREATE TABLE IF NOT EXISTS mkt_name_changes (
    symbol VARCHAR NOT NULL,
    old_name VARCHAR,
    new_name VARCHAR,
    effective_date DATE NOT NULL,
    PRIMARY KEY (symbol, effective_date)
);
"""


def _read(raw: bytes) -> pd.DataFrame:
    text = raw.decode("utf-8-sig", errors="replace")
    df = pd.read_csv(io.StringIO(text), dtype=str, keep_default_na=False)
    df.columns = [c.strip().upper().replace(" ", "_") for c in df.columns]
    df = df.loc[:, [c for c in df.columns if c and not c.startswith("UNNAMED")]]
    return df.apply(lambda s: s.str.strip())


def parse_equity_list(raw: bytes) -> pd.DataFrame:
    """EQUITY_L.csv or SME_EQUITY_L.csv -> securities rows."""
    df = _read(raw)
    return pd.DataFrame({
        "isin": df["ISIN_NUMBER"],
        "symbol": df["SYMBOL"],
        "name": df["NAME_OF_COMPANY"].map(clean_text),
        "exchange": "NSE",
        "series": df["SERIES"],
        "listed_on": df["DATE_OF_LISTING"].map(parse_date),
        "face_value": pd.to_numeric(df["FACE_VALUE"], errors="coerce"),
    }).query("isin != ''").reset_index(drop=True)


def parse_symbol_changes(raw: bytes) -> pd.DataFrame:
    df = _read(raw)
    out = pd.DataFrame({
        "old_symbol": df["OLD_SYMBOL"],
        "new_symbol": df["NEW_SYMBOL"],
        "effective_date": df["EFFECTIVE_DATE"].map(parse_date),
        "company": df["NAME_OF_THE_COMPANY"].map(clean_text),
    })
    return out.dropna(subset=["effective_date"]).drop_duplicates(
        ["old_symbol", "new_symbol", "effective_date"]).reset_index(drop=True)


def parse_name_changes(raw: bytes) -> pd.DataFrame:
    df = _read(raw)
    out = pd.DataFrame({
        "symbol": df["SYMBOL"],
        "old_name": df["OLD_NAME_OF_THE_COMPANY"].map(clean_text),
        "new_name": df["NEW_NAME_OF_THE_COMPANY"].map(clean_text),
        "effective_date": df["EFFECTIVE_DATE"].map(parse_date),
    })
    return out.dropna(subset=["effective_date"]).drop_duplicates(
        ["symbol", "effective_date"], keep="last").reset_index(drop=True)


def ensure_tables(store) -> None:
    store.con.execute(_MKT_SCHEMA)


def derive_from_prices(store, listed: set[str] | None = None
                       ) -> tuple[pd.DataFrame, pd.DataFrame]:
    """(securities rows for ISINs missing from the current lists, symbol_history rows).
    `listed` is the set of ISINs in today's lists; default: every ISIN with a name."""
    con = store.con
    latest = one(con, "SELECT max(trade_date) FROM prices_daily WHERE exchange='NSE'")[0]
    if latest is None:
        return pd.DataFrame(), pd.DataFrame()
    spans = con.execute("""
        SELECT isin, symbol, min(trade_date) AS first_day, max(trade_date) AS last_day,
               arg_max(series, trade_date) AS series
        FROM prices_daily WHERE exchange = 'NSE' AND isin IS NOT NULL
        GROUP BY isin, symbol""").df()
    for col in ("first_day", "last_day"):
        spans[col] = pd.to_datetime(spans[col]).dt.date
    cutoff = latest - timedelta(days=DELIST_GAP_DAYS)
    hist = pd.DataFrame({
        "isin": spans["isin"], "exchange": "NSE", "symbol": spans["symbol"],
        "valid_from": spans["first_day"],
        "valid_to": [None if d >= cutoff else d for d in spans["last_day"]],
    })
    per_isin = spans.sort_values("last_day").groupby("isin").agg(
        symbol=("symbol", "last"), series=("series", "last"), first_day=("first_day", "min"),
        last_day=("last_day", "max")).reset_index()
    known = listed if listed is not None else {r[0] for r in con.execute(
        "SELECT isin FROM securities WHERE name IS NOT NULL").fetchall()}
    gone = per_isin[~per_isin["isin"].isin(known)]
    secs = pd.DataFrame({
        "isin": gone["isin"], "symbol": gone["symbol"], "exchange": "NSE",
        "series": gone["series"],
        "delisted_on": [d if d < cutoff else None for d in gone["last_day"]],
    })
    return secs, hist


def build_symbol_history(store, changes: pd.DataFrame) -> pd.DataFrame:
    """prices-derived spans, plus pre-2020 names from symbolchange.csv for ISINs we know."""
    _, hist = derive_from_prices(store)
    if changes is None or changes.empty or hist.empty:
        return hist
    first_seen = hist.groupby("isin")["valid_from"].min()
    by_symbol = hist.sort_values("valid_from").groupby("symbol")["isin"].first()
    extra = []
    for ch in changes.sort_values("effective_date").itertuples():
        isin = by_symbol.get(ch.new_symbol)
        if isin is None or ch.effective_date > first_seen[isin]:
            continue  # change inside price coverage is already in the spans
        extra.append({"isin": isin, "exchange": "NSE", "symbol": ch.old_symbol,
                      "valid_from": date(1994, 11, 3),  # NSE cash market start: unknown
                      "valid_to": ch.effective_date - timedelta(days=1)})
    if extra:
        hist = pd.concat([hist, pd.DataFrame(extra)], ignore_index=True)
    return hist.drop_duplicates(["isin", "exchange", "symbol", "valid_from"])


def collect(store_path=None, offline: bool = False, fetcher=None) -> dict[str, int]:
    from alphaprint.core.http import Fetcher
    from alphaprint.core.timeutil import now_ist
    from alphaprint.engine.market.common import RawCache, fetch_raw, open_store, write_log

    today = now_ist().date().isoformat()
    fetcher = None if offline else (fetcher or Fetcher())
    cache = RawCache(SRC)
    log: list[dict] = []
    raws: dict[str, bytes] = {}
    for name, url in URLS.items():
        key = f"{name}_{today}"
        if offline:  # newest snapshot on disk
            keys = sorted(k for k in cache.all() if k.startswith(f"{name}_"))
            if not keys:
                continue
            key = keys[-1]
        res = fetch_raw(fetcher, SRC, key, url, "csv", cache, log)
        if res.content:
            raws[name] = res.content
    stats: dict[str, int] = {}
    with open_store(store_path) as s:
        ensure_tables(s)
        lists = [parse_equity_list(raws[n]) for n in ("EQUITY_L", "SME_EQUITY_L") if n in raws]
        listed: set[str] | None = None
        if lists:
            secs = pd.concat(lists, ignore_index=True)
            stats["listed"] = s.upsert_securities(secs)
            listed = set(secs["isin"])
        changes = parse_symbol_changes(raws["symbolchange"]) if "symbolchange" in raws else None
        if changes is not None:
            s.con.register("_chg", changes)
            s.con.execute("INSERT OR REPLACE INTO mkt_symbol_changes BY NAME SELECT * FROM _chg")
            s.con.unregister("_chg")
            stats["symbol_changes"] = len(changes)
        if "namechange" in raws:
            names = parse_name_changes(raws["namechange"])
            s.con.register("_nm", names)
            s.con.execute("INSERT OR REPLACE INTO mkt_name_changes BY NAME SELECT * FROM _nm")
            s.con.unregister("_nm")
            stats["name_changes"] = len(names)
        gone, _ = derive_from_prices(s, listed)
        if not gone.empty:
            stats["from_prices"] = s.upsert_securities(gone)
        hist = build_symbol_history(s, changes)
        if not hist.empty:
            s.con.execute("DELETE FROM symbol_history WHERE exchange = 'NSE'")
            s.con.register("_hist", hist)
            s.con.execute("INSERT INTO symbol_history BY NAME SELECT * FROM _hist")
            s.con.unregister("_hist")
            stats["symbol_history"] = len(hist)
        write_log(s, log)
    return stats
