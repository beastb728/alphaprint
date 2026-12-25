from datetime import date

import pandas as pd

from alphaprint.core.merge import merge_stores
from alphaprint.core.models import Event, EventType, SignalKind, SignalOutput
from alphaprint.core.store import Store
from alphaprint.core.timeutil import ist


def _event(public, payload_extra=None):
    payload = {"client_name": "X", "side": "buy", "quantity": 10, "price": 5.0,
               **(payload_extra or {})}
    return Event("nse_deals", EventType.BULK_DEAL, "AAA|2024-03-04|X", date(2024, 3, 4), public,
                 ist(2024, 3, 5), payload, symbol="AAA")


def _bars(day, close):
    return pd.DataFrame({"exchange": ["NSE"], "trade_date": [day], "symbol": ["AAA"],
                         "series": ["EQ"], "isin": ["INE000A00001"], "close": [close]})


def test_merge_combines_stores_and_keeps_rules(tmp_path):
    a, b, target = tmp_path / "market.duckdb", tmp_path / "filings.duckdb", tmp_path / "all.duckdb"
    with Store(a) as s:
        s.upsert_events([_event(ist(2024, 3, 4, 21))])
        s.upsert_prices(_bars(date(2024, 3, 4), 100.0))
        s.con.execute("CREATE TABLE mkt_holidays (holiday DATE PRIMARY KEY, description VARCHAR)")
        s.con.execute("INSERT INTO mkt_holidays VALUES ('2024-03-25', 'Holi')")
        s.write_signals([SignalOutput("S3", SignalKind.VETO, ist(2024, 3, 4, 21), "r",
                                      symbol="AAA", expires_at=ist(2024, 3, 8, 15, 30))], "run1")
    with Store(b) as s:
        s.upsert_events([_event(ist(2024, 3, 4, 19))])  # same fact, public earlier here
        s.con.execute("CREATE TABLE fil_progress (k VARCHAR PRIMARY KEY, v VARCHAR)")
        s.con.execute("INSERT INTO fil_progress VALUES ('bse', 'done')")
        s.log_fetch("bse_ann", "p1", "ok", rows=3)

    report = merge_stores(target, [a, b, tmp_path / "missing.duckdb", target])
    assert report.merged == [str(a), str(b)]
    assert set(report.skipped) == {str(tmp_path / "missing.duckdb"), str(target)}

    with Store(target) as t:
        ev = t.events(as_of=ist(2026, 1, 1))
        assert len(ev) == 1 and ev["first_public_at"][0] == ist(2024, 3, 4, 19)
        assert len(t.prices(date(2024, 3, 1), date(2024, 3, 31))) == 1
        assert len(t.signals(run_id="run1")) == 1
        assert t.con.execute("SELECT v FROM fil_progress").fetchall() == [("done",)]
        assert t.counts()["fetch_log"] == 1
        # Primary keys survive the copy, so collectors can keep upserting.
        t.con.execute("INSERT OR REPLACE INTO mkt_holidays VALUES ('2024-03-25', 'Holi (2)')")
        assert t.con.execute("SELECT count(*) FROM mkt_holidays").fetchall()[0][0] == 1

    # Merging again changes nothing: no duplicate fetch rows or signal runs.
    merge_stores(target, [a, b])
    with Store(target, read_only=True) as t:
        c = t.counts()
        assert c["fetch_log"] == 1 and c["signals"] == 1 and c["events"] == 1


def test_owner_wins_over_stale_copies_in_any_order(tmp_path):
    market, signals = tmp_path / "market.duckdb", tmp_path / "signals.duckdb"
    with Store(market) as s:
        s.upsert_prices(_bars(date(2024, 3, 4), 101.0))  # corrected price
        s.con.execute("CREATE TABLE mkt_notes (v VARCHAR)")
        s.con.execute("INSERT INTO mkt_notes VALUES ('fresh')")
    with Store(signals) as s:
        s.upsert_prices(_bars(date(2024, 3, 4), 100.0))  # stale snapshot
        s.upsert_prices(_bars(date(2024, 3, 5), 102.0))  # a key market lacks
        s.con.execute("CREATE TABLE mkt_notes (v VARCHAR)")
        s.con.execute("INSERT INTO mkt_notes VALUES ('stale')")
    target = tmp_path / "t.duckdb"
    report = merge_stores(target, [signals, market])  # stale copy merged first
    assert len(report.conflicts) == 1
    with Store(target, read_only=True) as t:
        px = t.prices(date(2024, 3, 1), date(2024, 3, 31)).set_index("trade_date")["close"]
        assert list(px) == [101.0, 102.0]
        assert t.con.execute("SELECT v FROM mkt_notes").fetchall() == [("fresh",)]


def test_paper_ledger_comes_from_the_daily_store(tmp_path):
    daily, backtest = tmp_path / "daily.duckdb", tmp_path / "backtest.duckdb"
    for p, v in ((daily, "live"), (backtest, "test")):
        with Store(p) as s:
            s.con.execute("CREATE TABLE bt_paper_steps (v VARCHAR)")
            s.con.execute("INSERT INTO bt_paper_steps VALUES (?)", [v])
            s.con.execute("CREATE TABLE bt_runs (v VARCHAR)")
            s.con.execute("INSERT INTO bt_runs VALUES (?)", [v])
    target = tmp_path / "t.duckdb"
    merge_stores(target, [daily, backtest])
    with Store(target, read_only=True) as t:
        assert t.con.execute("SELECT v FROM bt_paper_steps").fetchall() == [("live",)]
        assert t.con.execute("SELECT v FROM bt_runs").fetchall() == [("test",)]
