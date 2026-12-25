"""Shares outstanding and market cap per security -> `mkt_market_cap`.

Source: the daily press zip, member MCAP{DDMMYYYY}.csv ("Issue Size" = shares issued,
"Market Cap(Rs.)"): https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR{DDMMYY}.zip
History is sampled on the first session of each month (shares change rarely); `daily` adds
the latest session. Market cap on any date = close x shares from the latest sample.
"""

from __future__ import annotations

import io
from datetime import date, timedelta

import pandas as pd

from alphaprint.engine.market.common import NSE_ARCHIVES, unzip_all

SRC = "nse_pr_zip"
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
    PRIMARY KEY (trade_date, symbol, series)
);
"""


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
        s.con.execute(SCHEMA)
        done = done_keys(s, SRC)
        dates = sample_dates(s, start, end) + list(extra_dates or [])
    cache = RawCache(SRC)
    fetcher = None if offline else (fetcher or Fetcher())
    stats = {"files": 0, "rows": 0, "missing": 0}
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
            s.con.execute(SCHEMA)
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
    return stats
