from datetime import date

from alphaprint.core.store import Store
from alphaprint.daily.sync import mirror

from .conftest import RUN_DAY, bars, event, make_filings, make_market, weekdays


def counts(store, table, where="1=1"):
    return store.con.execute(f"SELECT count(*) FROM {table} WHERE {where}").fetchall()[0][0]


def test_mirror_copies_market_then_filings_without_touching_sources(tmp_path):
    market = make_market(tmp_path / "market.duckdb")
    filings = make_filings(tmp_path / "filings.duckdb")
    stamps = {p: p.stat().st_mtime_ns for p in (market, filings)}
    with Store(tmp_path / "work.duckdb") as work:
        got = mirror(work, market, "market", primary=True)
        assert got["prices_daily"] == counts(work, "prices_daily") > 0
        assert counts(work, "mkt_holidays") == 1
        got = mirror(work, filings, "filings", primary=False)
        assert got["events"] == 2 and got["flg_refdata"] == 1
        assert counts(work, "events", "source = 'nse_deals'") == 1
        assert counts(work, "events", "source = 'bse_ann'") == 2
        assert work.con.execute("SELECT count(*) FROM duckdb_databases() WHERE "
                                "database_name = 'src'").fetchall()[0][0] == 0
    assert {p: p.stat().st_mtime_ns for p in (market, filings)} == stamps


def test_mirror_is_repeatable_and_picks_up_new_rows(tmp_path):
    market = make_market(tmp_path / "market.duckdb")
    with Store(tmp_path / "work.duckdb") as work:
        mirror(work, market, "market", primary=True)
        n0 = counts(work, "prices_daily")
        mirror(work, market, "market", primary=True)
        assert counts(work, "prices_daily") == n0 and counts(work, "events") == 1
        with Store(market) as m:
            m.upsert_prices(bars(weekdays(date(2026, 1, 1), RUN_DAY)))
            m.upsert_events([event(7, "nse_deals", RUN_DAY)])
        got = mirror(work, market, "market", primary=True)
        assert counts(work, "prices_daily") == n0 + 2  # one new day, two symbols
        assert got["prices_daily"] < n0  # only the recent window was copied
        assert counts(work, "events") == 2


def test_events_of_a_source_are_replaced_so_deletions_carry_over(tmp_path):
    filings = make_filings(tmp_path / "filings.duckdb")
    with Store(tmp_path / "work.duckdb") as work:
        mirror(work, filings, "filings", primary=False)
        with Store(filings) as f:
            f.con.execute("DELETE FROM events WHERE natural_key = 'bse_ann-2'")
        mirror(work, filings, "filings", primary=False)
        assert counts(work, "events", "source = 'bse_ann'") == 1


def test_a_secondary_store_cannot_overwrite_market_tables(tmp_path):
    market = make_market(tmp_path / "market.duckdb")
    other = tmp_path / "other.duckdb"
    with Store(other) as s:
        s.con.execute("CREATE TABLE mkt_holidays (holiday DATE PRIMARY KEY, description "
                      "VARCHAR)")  # empty copy of a market table
        s.upsert_prices(bars([date(2025, 6, 2)]))
    with Store(tmp_path / "work.duckdb") as work:
        mirror(work, market, "market", primary=True)
        n = counts(work, "prices_daily")
        got = mirror(work, other, "filings", primary=False)
        assert "mkt_holidays" not in got and counts(work, "mkt_holidays") == 1
        assert got["prices_daily"] == 2 and counts(work, "prices_daily") == n + 2


def test_same_file_means_merged_store_and_nothing_to_do(tmp_path):
    market = make_market(tmp_path / "market.duckdb")
    with Store(market) as s:
        assert mirror(s, market, "market", primary=True) == {}
