from datetime import date

import pandas as pd
import pytest

from alphaprint.core.models import Event, EventType, SignalKind, SignalOutput, make_event_id
from alphaprint.core.raw import save_raw
from alphaprint.core.timeutil import NaiveDatetimeError, ist


def insider_event(first_public, key="pit-1", fetched=None, estimated=False):
    return Event(
        source="nse_pit",
        event_type=EventType.INSIDER_TRADE,
        natural_key=key,
        event_date=date(2026, 3, 2),
        first_public_at=first_public,
        fetched_at=fetched or first_public,
        isin="INE000A01011",
        symbol="ABC",
        exchange="NSE",
        pit_estimated=estimated,
        payload={
            "person_name": "Promoter One",
            "person_category": "Promoter",
            "txn_type": "Buy",
            "mode": "Market Purchase",
            "quantity": 10000,
            "value_inr": 2_500_000,
        },
    )


def test_event_rejects_naive_timestamps():
    from datetime import datetime

    with pytest.raises(NaiveDatetimeError):
        insider_event(datetime(2026, 3, 4, 18, 0))


def test_event_requires_payload_keys():
    with pytest.raises(ValueError, match="missing keys"):
        Event(source="nse", event_type=EventType.BULK_DEAL, natural_key="x",
              event_date=date(2026, 1, 1), first_public_at=ist(2026, 1, 1, 21),
              fetched_at=ist(2026, 1, 1, 21), symbol="ABC", payload={"client_name": "X"})


def test_event_id_is_deterministic():
    a = insider_event(ist(2026, 3, 4, 18))
    b = insider_event(ist(2026, 3, 5, 9))
    assert a.event_id == b.event_id == make_event_id("nse_pit", "insider_trade", "pit-1")


def test_point_in_time_filter(store):
    store.upsert_events([insider_event(ist(2026, 3, 4, 18, 30))])
    assert store.events(as_of=ist(2026, 3, 4, 18, 29)).empty
    df = store.events(as_of=ist(2026, 3, 4, 18, 30))
    assert len(df) == 1
    assert df.iloc[0]["payload"]["person_category"] == "Promoter"
    assert df.iloc[0]["first_public_at"].tzinfo is not None


def test_identifier_pairs_point_in_time_and_first_seen_order(store):
    from dataclasses import replace
    late = replace(insider_event(ist(2026, 3, 5, 10), key="pit-2"), isin="INE999Z01019",
                   symbol="XYZ")
    early = insider_event(ist(2026, 3, 4, 18, 30))
    again = insider_event(ist(2026, 3, 6, 9), key="pit-3")
    store.upsert_events([late, early, again])
    assert store.identifier_pairs(ist(2026, 3, 4, 18, 29)) == []
    assert store.identifier_pairs(ist(2026, 3, 7)) == [("INE000A01011", "ABC"),
                                                       ("INE999Z01019", "XYZ")]


def test_upsert_keeps_earliest_first_public(store):
    store.upsert_events([insider_event(ist(2026, 3, 5, 10), estimated=False)])
    store.upsert_events([insider_event(ist(2026, 3, 4, 18), estimated=True)])
    store.upsert_events([insider_event(ist(2026, 3, 6, 10))])
    df = store.events(as_of=ist(2026, 12, 31))
    assert len(df) == 1
    assert df.iloc[0]["first_public_at"] == pd.Timestamp(ist(2026, 3, 4, 18))
    assert bool(df.iloc[0]["pit_estimated"]) is True


def test_event_filters(store):
    store.upsert_events([insider_event(ist(2026, 3, 4, 18), key="a"),
                         insider_event(ist(2026, 3, 6, 18), key="b")])
    asof = ist(2026, 12, 31)
    assert len(store.events(as_of=asof, types=["insider_trade"])) == 2
    assert store.events(as_of=asof, types=["bulk_deal"]).empty
    assert len(store.events(as_of=asof, since=ist(2026, 3, 5))) == 1
    assert len(store.events(as_of=asof, isins=["INE000A01011"])) == 2


def bars(days, symbol="ABC", isin="INE000A01011", close=100.0):
    return pd.DataFrame({
        "exchange": "NSE", "trade_date": days, "symbol": symbol, "series": "EQ", "isin": isin,
        "open": close, "high": close, "low": close, "close": close, "volume": 1000,
        "delivery_qty": 500,
    })


def test_trading_days_and_next_open(store):
    # 2026-03-04 is a Wednesday; pretend 2026-03-05 is a holiday (no bar).
    store.upsert_prices(bars([date(2026, 3, 4), date(2026, 3, 6), date(2026, 3, 9)]))
    assert store.trading_days(date(2026, 3, 4), date(2026, 3, 9)) == [
        date(2026, 3, 4), date(2026, 3, 6), date(2026, 3, 9)]
    # Evening disclosure -> next trading day's open, skipping the holiday.
    assert store.next_open(ist(2026, 3, 4, 21, 0)) == ist(2026, 3, 6, 9, 15)
    # Pre-open disclosure on a trading day -> same day's open.
    assert store.next_open(ist(2026, 3, 6, 8, 0)) == ist(2026, 3, 6, 9, 15)
    # Exactly at the open is too late for that open.
    assert store.next_open(ist(2026, 3, 6, 9, 15)) == ist(2026, 3, 9, 9, 15)
    # Past the loaded range, weekdays stand in.
    assert store.next_open(ist(2026, 3, 9, 16, 0)) == ist(2026, 3, 10, 9, 15)


def test_adjusted_prices_for_split(store):
    store.upsert_prices(pd.concat([bars([date(2026, 3, 4)], close=500.0),
                                   bars([date(2026, 3, 6)], close=100.0)]))
    store.upsert_corporate_actions(pd.DataFrame([{
        "isin": "INE000A01011", "symbol": "ABC", "ex_date": date(2026, 3, 6),
        "action_type": "split", "adj_factor": 0.2,
    }]))
    raw = store.prices(date(2026, 3, 1), date(2026, 3, 31))
    adj = store.prices(date(2026, 3, 1), date(2026, 3, 31), adjusted=True)
    assert list(raw["close"]) == [500.0, 100.0]
    assert list(adj["close"]) == pytest.approx([100.0, 100.0])
    assert list(adj["volume"]) == [5000, 1000]


def test_upsert_prices_replaces(store):
    store.upsert_prices(bars([date(2026, 3, 4)], close=100.0))
    store.upsert_prices(bars([date(2026, 3, 4)], close=101.0))
    df = store.prices(date(2026, 3, 4), date(2026, 3, 4))
    assert list(df["close"]) == [101.0]


def test_signals_roundtrip(store):
    out = SignalOutput(signal_code="S3", kind=SignalKind.VETO, as_of=ist(2026, 3, 5, 9, 15),
                       isin="INE000A01011", symbol="ABC", reason="ASM entry",
                       expires_at=ist(2026, 3, 20, 15, 30), event_ids=["e1"])
    assert store.write_signals([out], run_id="r1") == 1
    df = store.signals(run_id="r1")
    assert df.iloc[0]["kind"] == "veto"
    assert df.iloc[0]["event_ids"] == ["e1"]


def test_fetch_log_and_snapshot(store, tmp_path, raw_root):
    path, digest = save_raw("nse_bulk", "2026-03-04", b"a,b\n1,2\n", "csv",
                            fetched_at=ist(2026, 3, 4, 21, 5), root=raw_root)
    assert path.read_bytes() == b"a,b\n1,2\n" and len(digest) == 64
    assert "nse_bulk/2026/03/04" in path.as_posix()
    store.log_fetch("nse_bulk", "2026-03-04", "ok", rows=1, raw_path=path, sha256=digest)
    assert store.last_fetch("nse_bulk") is not None
    copy = store.snapshot(tmp_path / "copy.duckdb")
    from alphaprint.core.store import Store

    with Store(copy, read_only=True) as ro:
        assert ro.counts()["fetch_log"] == 1


# -- coordinator fixes, 2026-12-25 ----------------------------------------------------------

def _bars(days):
    import pandas as pd

    return pd.DataFrame({"exchange": "NSE", "trade_date": days, "symbol": "AAA", "series": "EQ",
                         "isin": "INE000A00001", "close": 100.0})


def test_write_after_calendar_lookup(store):
    """duckdb 2.0.x: a half-read result used to block the next write."""
    from datetime import date

    store.upsert_prices(_bars([date(2026, 3, 2), date(2026, 3, 3)]))
    store.trading_days(date(2026, 3, 1), date(2026, 3, 10))
    store.counts()
    store.last_fetch("x")
    store.upsert_prices(_bars([date(2026, 3, 4)]))  # must not raise


def test_trading_days_fills_backfill_holes_but_keeps_holidays(store):
    from datetime import date

    # Bars in Jan and in Jun with nothing between: a backfill hole, filled with weekdays.
    store.upsert_prices(_bars([date(2026, 1, 5), date(2026, 1, 6), date(2026, 6, 1)]))
    days = store.trading_days(date(2026, 1, 5), date(2026, 6, 1))
    assert date(2026, 3, 10) in days and date(2026, 3, 14) not in days  # weekday in, Sat out
    # A short gap (a holiday) inside the loaded range stays a gap.
    store.upsert_prices(_bars([date(2026, 6, 3)]))
    assert date(2026, 6, 2) not in store.trading_days(date(2026, 6, 1), date(2026, 6, 3))
    # Beyond the last bar, known exchange holidays are skipped.
    store.con.execute("CREATE TABLE mkt_holidays (holiday DATE PRIMARY KEY, description VARCHAR)")
    store.con.execute("INSERT INTO mkt_holidays VALUES ('2026-06-05', 'test holiday')")
    later = store.trading_days(date(2026, 6, 4), date(2026, 6, 9))
    assert date(2026, 6, 5) not in later and date(2026, 6, 8) in later


def test_old_store_gains_asset_class_and_filters(tmp_path):
    import duckdb

    from alphaprint.core.models import AssetClass, SignalKind, SignalOutput
    from alphaprint.core.store import Store
    from alphaprint.core.timeutil import ist

    path = tmp_path / "old.duckdb"
    con = duckdb.connect(str(path))
    con.execute("CREATE TABLE signals (run_id VARCHAR NOT NULL, signal_code VARCHAR NOT NULL, "
                "kind VARCHAR NOT NULL, as_of TIMESTAMPTZ NOT NULL, isin VARCHAR, symbol VARCHAR, "
                "strength DOUBLE, hold_days INTEGER, expires_at TIMESTAMPTZ, reason VARCHAR, "
                "event_ids JSON, created_at TIMESTAMPTZ NOT NULL)")
    con.close()
    with Store(path) as s:
        t = ist(2026, 3, 2, 10)
        s.write_signals([
            SignalOutput("S1", SignalKind.LONG_ENTRY, t, "eq", isin="INE000A00001", hold_days=40),
            SignalOutput("S8", SignalKind.THROTTLE, t, "carry", strength=0.5, expires_at=t,
                         asset_class=AssetClass.CRYPTO),
        ], "r1")
        assert set(s.signals()["asset_class"]) == {"in_equity", "crypto"}
        assert list(s.signals(asset_classes=["in_equity"])["signal_code"]) == ["S1"]

        from alphaprint.backtest.data import normalise_signals

        assert list(normalise_signals(s.signals())["signal_code"]) == ["S1"]
        assert len(normalise_signals(s.signals(), asset_class=None)) == 2


def test_token_unlock_event():
    from datetime import date

    import pytest

    from alphaprint.core.models import Event, EventType
    from alphaprint.core.timeutil import ist

    payload = {"token": "ARB", "category": "team", "amount": 1.1e9, "pct_supply": 11.0,
               "superseded_on": None}
    e = Event("unlocks_csv", EventType.TOKEN_UNLOCK, "ARB|2024-03-16|team", date(2024, 3, 16),
              ist(2023, 3, 16), ist(2026, 12, 25), payload, symbol="ARB")
    assert e.event_type is EventType.TOKEN_UNLOCK
    with pytest.raises(ValueError):
        Event("unlocks_csv", EventType.TOKEN_UNLOCK, "k", date(2024, 3, 16), ist(2023, 3, 16),
              ist(2026, 12, 25), {"token": "ARB"}, symbol="ARB")
