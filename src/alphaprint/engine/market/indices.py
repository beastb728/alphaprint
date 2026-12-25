"""NSE index daily bars -> `prices_daily` rows with series 'IDX' and no ISIN (the backtest
reads symbol 'NIFTY 50' as its benchmark).

Source, one month per request (the JSON stops at 70 rows):
  https://www.nseindia.com/api/historicalOR/indicesHistory?indexType={NAME}&from=DD-MM-YYYY
      &to=DD-MM-YYYY
Turnover is published in crore and stored in rupees.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from urllib.parse import quote

import pandas as pd

from alphaprint.engine.market.common import NSE_WWW, month_chunks, parse_date

SRC = "nse_index_history"
SERIES = "IDX"
INDICES = ("NIFTY 50", "NIFTY 500", "NIFTY MIDCAP 150", "NIFTY SMALLCAP 250")


def url(name: str, start: date, end: date) -> str:
    return (f"{NSE_WWW}/api/historicalOR/indicesHistory?indexType={quote(name)}"
            f"&from={start:%d-%m-%Y}&to={end:%d-%m-%Y}")


def parse(raw: bytes) -> pd.DataFrame:
    data = json.loads(raw)
    rows = data.get("data", []) if isinstance(data, dict) else data
    out = []
    for r in rows:
        d = parse_date(r.get("EOD_TIMESTAMP"))
        if d is None or r.get("EOD_CLOSE_INDEX_VAL") is None:
            continue
        turnover_cr = r.get("HIT_TURN_OVER")
        out.append({
            "exchange": "NSE", "trade_date": d, "symbol": r["EOD_INDEX_NAME"].strip().upper(),
            "series": SERIES, "isin": None, "open": r.get("EOD_OPEN_INDEX_VAL"),
            "high": r.get("EOD_HIGH_INDEX_VAL"), "low": r.get("EOD_LOW_INDEX_VAL"),
            "close": r.get("EOD_CLOSE_INDEX_VAL"), "last": r.get("EOD_CLOSE_INDEX_VAL"),
            "volume": int(r["HIT_TRADED_QTY"]) if r.get("HIT_TRADED_QTY") else None,
            "turnover": turnover_cr * 1e7 if turnover_cr is not None else None,
        })
    df = pd.DataFrame(out)
    if not df.empty:
        df = df.sort_values("trade_date").drop_duplicates(["trade_date", "symbol"], keep="last")
        df["prev_close"] = df.groupby("symbol")["close"].shift(1)
    return df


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
    stats = {"chunks": 0, "rows": 0}
    for name in INDICES:
        for a, b in month_chunks(start, end):
            key = f"{name.replace(' ', '_')}_{a:%Y%m}"
            final = b < today - timedelta(days=3)
            if offline and cache.get(key) is None:
                continue
            if key in done and final and not force:
                continue
            log: list[dict] = []
            res = fetch_raw(fetcher, SRC, key, url(name, a, b), "json", cache, log,
                            refresh=not final and not offline)
            df = parse(res.content) if res.content else pd.DataFrame()
            with open_store(store_path) as s:
                n = s.upsert_prices(df) if not df.empty else 0
                for e in log:
                    e["rows"] = n
                write_log(s, log)
            stats["chunks"] += 1
            stats["rows"] += n
    with open_store(store_path) as s:  # prev_close across month boundaries
        s.con.execute("""
            UPDATE prices_daily p SET prev_close = q.prev FROM (
                SELECT trade_date, symbol, lag(close) OVER (PARTITION BY symbol
                       ORDER BY trade_date) AS prev
                FROM prices_daily WHERE series = 'IDX') q
            WHERE p.series = 'IDX' AND p.symbol = q.symbol AND p.trade_date = q.trade_date
              AND q.prev IS NOT NULL""")
    return stats
