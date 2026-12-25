from datetime import date
from pathlib import Path

import pandas as pd

from alphaprint.core.models import EventType
from alphaprint.core.timeutil import ist
from alphaprint.engine.market import deals

FIX = Path(__file__).parents[2] / "fixtures" / "engine" / "market"


def _rows(name):
    return deals.parse_deals_csv((FIX / name).read_bytes())


def test_history_csv_parses_indian_number_format():
    rows = _rows("bulk_deals_history_sample.csv")
    assert len(rows) == 11
    cipla = next(r for r in rows if r["symbol"] == "CIPLA")
    assert cipla["trade_date"] == date(2024, 12, 2)
    assert cipla["quantity"] == 4943250 and cipla["price"] == 1518.75
    assert cipla["side"] == "sell" and cipla["client_name"] == "RUMANA HAMIED"
    assert cipla["remarks"] is None
    assert cipla["raw"]["symbol"] == "CIPLA"


def test_history_events_pit_and_duplicates():
    rows = _rows("bulk_deals_history_sample.csv")
    evs = deals.to_events("bulk", rows, ist(2026, 12, 25, 11), "u")
    assert len(evs) == 11
    assert len({e.event_id for e in evs}) == 11  # repeated WANBURY row kept as #1
    e = evs[0]
    assert e.event_type is EventType.BULK_DEAL
    assert e.first_public_at == ist(2024, 12, 2, 21, 0) and e.pit_estimated
    assert e.payload["value_inr"] == 186728 * 83.29


def test_block_history_has_regime_and_live_layout():
    hist = deals.to_events("block", _rows("block_deals_history_sample.csv"), ist(2026, 1, 1), "u")
    assert hist[0].payload["regime"] == "pre_dec2025"
    assert hist[0].payload["quantity"] == 92912 and hist[0].payload["price"] == 1142.35
    live_rows = _rows("block_live_sample.csv")
    assert {r["symbol"] for r in live_rows} >= {"DIVISLAB", "RELIANCE", "M&MFIN"}
    live = deals.to_events("block", live_rows, ist(2026, 12, 24, 18, 5), "u", live=True)
    assert live[0].payload["regime"] == "post_dec2025"
    assert live[0].first_public_at == ist(2026, 12, 24, 18, 5) and not live[0].pit_estimated


def test_live_and_history_dedupe_to_one_event(store):
    live_rows = _rows("bulk_live_sample.csv")
    live = deals.to_events("bulk", live_rows, ist(2026, 12, 24, 19, 30), "live", live=True)
    late = deals.to_events("bulk", live_rows, ist(2026, 12, 26, 10), "hist")
    assert [e.event_id for e in live] == [e.event_id for e in late]
    store.upsert_events(late)
    store.upsert_events(live)
    df = store.events(as_of=ist(2026, 12, 31), types=["bulk_deal"])
    assert len(df) == len(live_rows)
    assert (df.first_public_at.dt.hour == 19).all()  # earliest seen time kept
    assert not df.pit_estimated.any()
    assert store.events(as_of=ist(2026, 12, 24, 19), types=["bulk_deal"]).empty


def test_isin_lookup_uses_prices(store):
    store.upsert_prices(pd.DataFrame([{
        "exchange": "NSE", "trade_date": date(2024, 12, 2), "symbol": "CIPLA", "series": "EQ",
        "isin": "INE059A01026", "close": 1500.0}]))
    rows = _rows("bulk_deals_history_sample.csv")
    m = deals.isin_lookup(store, rows)
    assert m[("CIPLA", date(2024, 12, 2))] == "INE059A01026"
    ev = next(e for e in deals.to_events("bulk", rows, ist(2026, 1, 1), "u", isins=m)
              if e.symbol == "CIPLA")
    assert ev.isin == "INE059A01026"


def test_json_or_html_error_page_gives_no_rows():
    assert deals.parse_deals_csv(b'{"error": "x"}') == []
    assert deals.parse_deals_csv(b"<html>blocked</html>") == []


def test_finalize_fills_missing_isins(store):
    from alphaprint.engine.market.finalize import fill_event_isins

    rows = _rows("bulk_deals_history_sample.csv")
    store.upsert_events(deals.to_events("bulk", rows, ist(2026, 1, 1), "u"))
    store.upsert_prices(pd.DataFrame([{
        "exchange": "NSE", "trade_date": date(2024, 11, 29), "symbol": "CIPLA", "series": "EQ",
        "isin": "INE059A01026", "close": 1500.0}]))
    assert fill_event_isins(store) == 1
    got = store.con.execute("SELECT DISTINCT isin FROM events WHERE symbol = 'CIPLA'").fetchall()
    assert got == [("INE059A01026",)]
