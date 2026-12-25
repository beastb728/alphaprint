"""Post-backfill pass, offline: everything that depends on the full price history.

- securities: delisted ISINs and symbol_history re-derived from prices_daily
- corporate actions: rights factors from cum-rights closes, factors copied to older ISINs
- events from this workstream with no ISIN: filled from prices_daily by symbol, nearest date
- surveillance events rebuilt from the stored snapshots
"""

from __future__ import annotations

from alphaprint.engine.market import corpactions, securities, surveillance
from alphaprint.engine.market.common import open_store

EVENT_SOURCES = ("nse_deals", "nse_surveillance", "nse_ipo")


def fill_event_isins(store) -> int:
    before = store.con.execute(
        "SELECT count(*) FROM events WHERE isin IS NULL AND list_contains(?::VARCHAR[], source)",
        [list(EVENT_SOURCES)]).fetchall()[0][0]
    store.con.execute("""
        UPDATE events e SET isin = m.isin FROM (
            SELECT e2.event_id, arg_min(p.isin, abs(date_diff('day', p.trade_date,
                   e2.event_date))) AS isin
            FROM events e2 JOIN prices_daily p
              ON p.symbol = e2.symbol AND p.isin IS NOT NULL AND p.exchange = 'NSE'
            WHERE e2.isin IS NULL AND list_contains(?::VARCHAR[], e2.source)
            GROUP BY e2.event_id) m
        WHERE e.event_id = m.event_id""", [list(EVENT_SOURCES)])
    after = store.con.execute(
        "SELECT count(*) FROM events WHERE isin IS NULL AND list_contains(?::VARCHAR[], source)",
        [list(EVENT_SOURCES)]).fetchall()[0][0]
    return before - after


def run(store_path=None) -> dict[str, int]:
    from alphaprint.core.timeutil import now_ist

    stats = {f"securities_{k}": v
             for k, v in securities.collect(store_path=store_path, offline=True).items()}
    with open_store(store_path) as s:
        stats["rights_filled"] = corpactions.fill_rights_factors(s)
        stats["ca_linked"] = corpactions.link_isins(s)
        stats["surveillance_events"] = surveillance.rebuild_events(s, now_ist())
        stats["event_isins_filled"] = fill_event_isins(s)  # after the rebuild re-creates them
    return stats
