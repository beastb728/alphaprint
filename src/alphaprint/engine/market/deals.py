"""NSE bulk and block deals -> `bulk_deal` / `block_deal` events.

Sources:
- History (2020+), one CSV per month and deal type (the JSON form of this API stops at 70
  rows, the CSV form does not):
  https://www.nseindia.com/api/historicalOR/bulk-block-short-deals
      ?optionType={bulk_deals|block_deals}&from=DD-MM-YYYY&to=DD-MM-YYYY&csv=true
- Live, today's deals only, published after the close:
  https://nsearchives.nseindia.com/content/equities/{bulk|block}.csv

Point in time: NSE publishes bulk deals by 21:00 on the trade date (block deals earlier, after
each window). History gets trade date 21:00 IST with pit_estimated=True. A live fetch made
before 21:00 is an observed time and wins (the store keeps the earliest first_public_at).

Both sources produce the same natural key, so a deal seen live and again in the history file is
one event.
"""

from __future__ import annotations

import csv
import io
from collections import Counter
from datetime import date, datetime, time, timedelta

from alphaprint.core.models import Event, EventType
from alphaprint.core.timeutil import at_ist
from alphaprint.engine.market.common import (
    NSE_ARCHIVES,
    NSE_WWW,
    clean_text,
    month_chunks,
    num,
    parse_date,
)

SRC_HIST = "nse_deals_history"
SRC_LIVE = "nse_deals_live"
EVENT_SOURCE = "nse_deals"
PUBLISH_TIME = time(21, 0)
KINDS = {"bulk": EventType.BULK_DEAL, "block": EventType.BLOCK_DEAL}

# Block-deal framework reset (SEBI, Oct 2025; NSE live from December 2025): minimum order
# ₹25 crore (was ₹10 crore) and two price-banded windows. Older block deals are a different
# regime; the payload carries `regime` so signals can split them.
BLOCK_RULE_CHANGE = date(2025, 12, 1)


def history_url(kind: str, start: date, end: date) -> str:
    return (f"{NSE_WWW}/api/historicalOR/bulk-block-short-deals?optionType={kind}_deals"
            f"&from={start:%d-%m-%Y}&to={end:%d-%m-%Y}&csv=true")


def live_url(kind: str) -> str:
    return f"{NSE_ARCHIVES}/content/equities/{kind}.csv"


_COLS = {
    "date": "date", "symbol": "symbol", "security name": "security_name",
    "client name": "client_name", "buy / sell": "side", "buy/sell": "side",
    "quantity traded": "quantity", "trade price / wght. avg. price": "price",
    "remarks": "remarks",
}


def parse_deals_csv(raw: bytes) -> list[dict]:
    """Either CSV layout -> list of normalised dicts (raw row kept under 'raw')."""
    text = raw.decode("utf-8-sig", errors="replace").strip()
    if not text or text.startswith(("{", "<")):
        return []
    reader = csv.reader(io.StringIO(text))
    header = [clean_text(h).lower() for h in next(reader, [])]
    keys = [_COLS.get(h) for h in header]
    rows = []
    for rec in reader:
        if not rec or all(not c.strip() for c in rec):
            continue
        raw_row = {header[i]: rec[i].strip() for i in range(min(len(header), len(rec)))}
        d = {keys[i]: rec[i].strip() for i in range(min(len(keys), len(rec))) if keys[i]}
        trade_date = parse_date(d.get("date"))
        side = (d.get("side") or "").strip().lower()
        if trade_date is None or side not in ("buy", "sell"):
            continue
        rows.append({
            "trade_date": trade_date,
            "symbol": (d.get("symbol") or "").strip().upper(),
            "security_name": clean_text(d.get("security_name")),
            "client_name": clean_text(d.get("client_name")),
            "side": side,
            "quantity": num(d.get("quantity")),
            "price": num(d.get("price")),
            "remarks": None if (d.get("remarks") or "-").strip() in ("-", "") else
            clean_text(d.get("remarks")),
            "raw": raw_row,
        })
    return rows


def _natural_key(kind: str, r: dict, n: int) -> str:
    qty = int(r["quantity"]) if r["quantity"] is not None else ""
    price = f"{r['price']:.4f}" if r["price"] is not None else ""
    base = f"{kind}|{r['trade_date']:%Y-%m-%d}|{r['symbol']}|{r['client_name'].upper()}|" \
           f"{r['side']}|{qty}|{price}"
    return base if n == 0 else f"{base}#{n}"


def to_events(kind: str, rows: list[dict], fetched_at: datetime, source_url: str | None,
              live: bool = False, isins: dict[tuple[str, date], str] | None = None
              ) -> list[Event]:
    """Rows of one file -> events. Identical rows in one file get #1, #2 suffixes so a
    genuinely repeated deal is not collapsed."""
    seen: Counter[str] = Counter()
    events = []
    for r in rows:
        key0 = _natural_key(kind, r, 0)
        n = seen[key0]
        seen[key0] += 1
        publish = at_ist(r["trade_date"], PUBLISH_TIME)
        if live and fetched_at < publish:
            first_public, estimated = fetched_at, False
        else:
            first_public, estimated = publish, True
        qty, price = r["quantity"], r["price"]
        payload = {
            "client_name": r["client_name"], "side": r["side"], "quantity": qty,
            "price": price, "value_inr": qty * price if qty and price else None,
            "security_name": r["security_name"], "remarks": r["remarks"], "raw": r["raw"],
        }
        if kind == "block":
            payload["regime"] = ("post_dec2025" if r["trade_date"] >= BLOCK_RULE_CHANGE
                                 else "pre_dec2025")
        events.append(Event(
            source=EVENT_SOURCE, event_type=KINDS[kind], natural_key=_natural_key(kind, r, n),
            event_date=r["trade_date"], first_public_at=first_public, fetched_at=fetched_at,
            payload=payload, symbol=r["symbol"], exchange="NSE", source_url=source_url,
            pit_estimated=estimated,
            isin=(isins or {}).get((r["symbol"], r["trade_date"])),
        ))
    return events


def isin_lookup(store, rows: list[dict]) -> dict[tuple[str, date], str]:
    """(symbol, trade_date) -> ISIN from prices_daily (that day, else nearest), then the
    securities master."""
    if not rows:
        return {}
    pairs = {(r["symbol"], r["trade_date"]) for r in rows}
    import pandas as pd

    df = pd.DataFrame(sorted(pairs), columns=["symbol", "trade_date"])
    store.con.register("_pairs", df)
    try:
        got = store.con.execute("""
            SELECT q.symbol, q.trade_date,
                   coalesce(
                     (SELECT p.isin FROM prices_daily p WHERE p.symbol = q.symbol
                        AND p.isin IS NOT NULL
                      ORDER BY abs(date_diff('day', p.trade_date, q.trade_date)) LIMIT 1),
                     (SELECT s.isin FROM securities s WHERE s.symbol = q.symbol LIMIT 1))
            FROM _pairs q""").fetchall()
    finally:
        store.con.unregister("_pairs")
    return {(s, d): i for s, d, i in got if i}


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
        done = done_keys(s, SRC_HIST)
    cache = RawCache(SRC_HIST)
    fetcher = None if offline else (fetcher or Fetcher())
    stats = {"chunks": 0, "bulk_deal": 0, "block_deal": 0}
    for kind, etype in KINDS.items():
        for a, b in month_chunks(start, end):
            key = f"{kind}_{a:%Y%m%d}_{b:%Y%m%d}"
            final = b < today - timedelta(days=3)
            if offline and cache.get(key) is None:
                continue
            if key in done and final and not force:
                continue
            log: list[dict] = []
            res = fetch_raw(fetcher, SRC_HIST, key, history_url(kind, a, b), "csv", cache, log,
                            refresh=not final and not offline)
            stats["chunks"] += 1
            rows = parse_deals_csv(res.content) if res.content else []
            with open_store(store_path) as s:
                evs = to_events(kind, rows, res.fetched_at, history_url(kind, a, b),
                                isins=isin_lookup(s, rows))
                n = s.upsert_events(evs)
                for entry in log:
                    entry["rows"] = n
                write_log(s, log)
            stats[etype.value] += n
    return stats


def collect_live(store_path=None, fetcher=None) -> dict[str, int]:
    """Today's bulk.csv and block.csv. Keyed by fetch time so each snapshot is kept."""
    from alphaprint.core.http import Fetcher
    from alphaprint.core.timeutil import now_ist
    from alphaprint.engine.market.common import RawCache, fetch_raw, open_store, write_log

    fetcher = fetcher or Fetcher()
    stats = {}
    for kind in KINDS:
        log: list[dict] = []
        key = f"{kind}_{now_ist():%Y%m%dT%H%M}"
        res = fetch_raw(fetcher, SRC_LIVE, key, live_url(kind), "csv", RawCache(SRC_LIVE), log)
        rows = parse_deals_csv(res.content) if res.content else []
        with open_store(store_path) as s:
            evs = to_events(kind, rows, res.fetched_at, live_url(kind), live=True,
                            isins=isin_lookup(s, rows))
            n = s.upsert_events(evs)
            for entry in log:
                entry["rows"] = n
            write_log(s, log)
        stats[kind] = n
    return stats
