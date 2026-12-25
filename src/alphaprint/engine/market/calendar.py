"""NSE trading holidays (current year) -> `mkt_holidays`, used to date the next session
beyond the last loaded bar. Source: https://www.nseindia.com/api/holiday-master?type=trading
(segment CM). Past sessions come from prices_daily itself."""

from __future__ import annotations

import json
from datetime import date

from alphaprint.engine.market.common import NSE_WWW, parse_date

SRC = "nse_holidays"
URL = f"{NSE_WWW}/api/holiday-master?type=trading"
SCHEMA = """
CREATE TABLE IF NOT EXISTS mkt_holidays (
    holiday DATE PRIMARY KEY,
    description VARCHAR
);
"""


def parse_holidays(raw: bytes, segment: str = "CM") -> dict[date, str]:
    data = json.loads(raw)
    out = {}
    for r in data.get(segment, []):
        d = parse_date(r.get("tradingDate"))
        if d:
            out[d] = (r.get("description") or "").strip()
    return out


def refresh(store, fetcher=None, offline: bool = False) -> set[date]:
    """Fetch this year's list (once per day, cached raw) and return every known holiday."""
    from alphaprint.core.http import Fetcher
    from alphaprint.core.timeutil import now_ist
    from alphaprint.engine.market.common import RawCache, fetch_raw, write_log

    store.con.execute(SCHEMA)
    cache = RawCache(SRC)
    key = f"holidays_{now_ist():%Y-%m-%d}"
    log: list[dict] = []
    raw = None
    if offline:
        keys = sorted(k for k in cache.all() if k.startswith("holidays_"))
        if keys:
            raw = cache.get(keys[-1]).read_bytes()
    else:
        res = fetch_raw(fetcher or Fetcher(), SRC, key, URL, "json", cache, log)
        raw = res.content
    if raw:
        for d, desc in parse_holidays(raw).items():
            store.con.execute("INSERT OR REPLACE INTO mkt_holidays VALUES (?, ?)", [d, desc])
    write_log(store, log)
    return known(store)


def known(store) -> set[date]:
    store.con.execute(SCHEMA)
    return {r[0] for r in store.con.execute("SELECT holiday FROM mkt_holidays").fetchall()}
