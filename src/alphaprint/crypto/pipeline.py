"""Backfill and daily-collect orchestration for the crypto collectors."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta

from alphaprint.core.store import Store
from alphaprint.crypto import tables
from alphaprint.crypto.binance import HISTORY_START, BinanceCollector
from alphaprint.crypto.deribit import DVOL_START, TRADES_START, DeribitCollector
from alphaprint.crypto.rawio import RawFetcher
from alphaprint.crypto.universe import FUTURES_DEFAULT, OPTIONS_CURRENCIES, all_assets, spot_symbol

Log = Callable[[str], None]


def _step(log: Log, what: str, fn: Callable[[], int]) -> int:
    try:
        n = fn()
        log(f"  {what}: {n} rows")
        return n
    except Exception as exc:  # noqa: BLE001 - one failed source must not stop the others
        log(f"  {what}: FAILED {type(exc).__name__}: {exc}")
        return 0


def backfill(store: Store, *, start: date = HISTORY_START, assets: Sequence[str] | None = None,
             futures_assets: Sequence[str] = FUTURES_DEFAULT,
             options: Sequence[str] = OPTIONS_CURRENCIES, parts: Sequence[str] | None = None,
             raw: RawFetcher | None = None, log: Log = print) -> dict[str, int]:
    """Full history from `start`. Re-runnable: finished archive files are re-read from raw."""
    raw = raw or RawFetcher(store)
    want = set(parts or ("spot", "futures", "oi", "deribit", "skew", "unlocks"))
    bn, db = BinanceCollector(store, raw, log), DeribitCollector(store, raw, log)
    out: dict[str, int] = {}
    if "spot" in want:
        log("spot klines (data-api.binance.vision)")
        for a in assets or all_assets():
            out[f"spot:{a}"] = _step(log, a, lambda a=a: bn.spot_klines(a, start))
    if "futures" in want:
        log("futures archive (data.binance.vision)")
        for a in futures_assets:
            out[f"funding:{a}"] = _step(log, f"{a} funding", lambda a=a: bn.funding(a, start))
            out[f"premium:{a}"] = _step(log, f"{a} premium index",
                                        lambda a=a: bn.premium_index(a, start))
            out[f"quarterly:{a}"] = _step(log, f"{a} quarterly futures",
                                          lambda a=a: bn.quarterly_klines(a, start))
    if "oi" in want:
        log("open interest (daily metrics files)")
        for a in futures_assets:
            out[f"oi:{a}"] = _step(log, f"{a} open interest",
                                   lambda a=a: bn.open_interest(a, max(start, date(2020, 9, 1))))
    if "deribit" in want:
        log("deribit (DVOL, perpetual funding)")
        for c in options:
            out[f"dvol:{c}"] = _step(log, f"{c} DVOL", lambda c=c: db.dvol(c, max(start,
                                                                                  DVOL_START)))
            out[f"dfunding:{c}"] = _step(log, f"{c} perp funding", lambda c=c: db.funding(c, start))
    if "skew" in want:
        log("deribit option skew (archived trades, last hour of each day)")
        for c in options:
            out[f"skew:{c}"] = _step(log, f"{c} RR25 history",
                                     lambda c=c: db.skew_history(c, max(start, TRADES_START),
                                                                 refresh=True))
            out[f"skew_live:{c}"] = _step(log, f"{c} RR25 live",
                                          lambda c=c: int(db.skew_live(c) is not None))
    if "unlocks" in want:
        from alphaprint.crypto.unlocks import load_unlocks, store_unlocks
        out["unlocks"] = _step(log, "unlock calendar -> cx_unlocks",
                               lambda: store_unlocks(store, load_unlocks()))
    log(f"network fetches: {raw.network_fetches}")
    return out


def collect(store: Store, *, assets: Sequence[str] | None = None,
            futures_assets: Sequence[str] = FUTURES_DEFAULT,
            options: Sequence[str] = OPTIONS_CURRENCIES, raw: RawFetcher | None = None,
            log: Log = print) -> dict[str, int]:
    """Daily incremental update: the last few weeks of every source plus a live skew snapshot."""
    raw = raw or RawFetcher(store)
    bn, db = BinanceCollector(store, raw, log), DeribitCollector(store, raw, log)
    today = datetime.now(UTC).date()
    out: dict[str, int] = {}
    log("spot klines")
    for a in assets or all_assets():
        last = bn.last_open_time("spot", spot_symbol(a))
        since = (last.astimezone(UTC).date() - timedelta(days=3)) if last else HISTORY_START
        out[f"spot:{a}"] = _step(log, a, lambda a=a, s=since: bn.spot_klines(a, s))
    recent = (today - timedelta(days=40)).replace(day=1)
    log("futures archive")
    for a in futures_assets:
        out[f"funding:{a}"] = _step(log, f"{a} funding", lambda a=a: bn.funding(a, recent))
        out[f"premium:{a}"] = _step(log, f"{a} premium", lambda a=a: bn.premium_index(a, recent))
        out[f"quarterly:{a}"] = _step(log, f"{a} quarterly",
                                      lambda a=a: bn.quarterly_klines(a, recent))
        out[f"oi:{a}"] = _step(log, f"{a} open interest", lambda a=a: bn.open_interest(a, recent))
    log("deribit")
    for c in options:
        out[f"dvol:{c}"] = _step(log, f"{c} DVOL", lambda c=c: db.dvol(c, today - timedelta(30)))
        out[f"dfunding:{c}"] = _step(log, f"{c} perp funding",
                                     lambda c=c: db.funding(c, today - timedelta(days=35)))
        out[f"skew:{c}"] = _step(log, f"{c} RR25 (yesterday, trades)",
                                 lambda c=c: db.skew_history(c, today - timedelta(days=3)))
        out[f"skew_live:{c}"] = _step(log, f"{c} RR25 live",
                                      lambda c=c: int(db.skew_live(c) is not None))
    log(f"network fetches: {raw.network_fetches}")
    return out


def coverage(store: Store) -> list[tuple]:
    """First and last day and row count per series, for status output."""
    tables.ensure_tables(store)
    q = """
    SELECT 'klines:' || market AS series, symbol, min(open_time)::DATE, max(open_time)::DATE,
           count(*) FROM cx_klines_daily GROUP BY ALL
    UNION ALL SELECT 'funding:' || venue, symbol, min(funding_time)::DATE,
           max(funding_time)::DATE, count(*) FROM cx_funding GROUP BY ALL
    UNION ALL SELECT 'open_interest', symbol, min(day), max(day), count(*)
           FROM cx_open_interest GROUP BY ALL
    UNION ALL SELECT 'dvol', currency, min(open_time)::DATE, max(open_time)::DATE, count(*)
           FROM cx_dvol_daily GROUP BY ALL
    UNION ALL SELECT 'skew:' || method, currency, min(as_of)::DATE, max(as_of)::DATE, count(*)
           FROM cx_options_skew GROUP BY ALL
    ORDER BY 1, 2
    """
    return store.con.execute(q).fetchall()
