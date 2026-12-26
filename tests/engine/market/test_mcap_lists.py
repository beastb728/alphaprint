"""Market cap before Feb 2024: NSE's market-cap ranking lists, carried forward monthly."""

from datetime import date
from pathlib import Path

import duckdb
import pandas as pd
import pytest

from alphaprint.core.raw import save_raw
from alphaprint.core.store import Store
from alphaprint.engine.market import mcap

FIX = Path(__file__).parents[2] / "fixtures" / "engine" / "market"
OLD = FIX / "MCAP31122019_sample.xlsx"  # rupees, no unit in the header
NEW = FIX / "MCAP31122023_sample.xlsx"  # lakhs, "*Not available for trading" rows


def test_old_list_is_in_rupees():
    df = mcap.parse_mcap_list(OLD.read_bytes())
    assert list(df.symbol) == ["RELIANCE", "TCS", "INFY", "SABEVENTS"]  # note rows dropped
    rel = df.set_index("symbol").market_cap
    assert rel["RELIANCE"] / 1e7 == pytest.approx(959_787, rel=1e-5)
    assert rel["SABEVENTS"] == pytest.approx(6_814_412.15)


def test_new_list_is_in_lakhs_and_skips_untraded():
    df = mcap.parse_mcap_list(NEW.read_bytes())
    assert list(df.symbol) == ["RELIANCE", "TCS", "INFY"]  # ZICOM etc. not available
    assert df.set_index("symbol").market_cap["RELIANCE"] / 1e7 == pytest.approx(1_748_896,
                                                                                 rel=1e-5)


def test_unit_from_size_when_header_is_silent():
    assert mcap._unit("Market Capitalisation", [9.6e12]) == 1.0
    assert mcap._unit("Market Capitalisation", [1.7e8]) == 1e5
    assert mcap._unit("Market Capitalisation", [1.7e6]) == 1e7
    assert mcap._unit("Market cap (Rs in Lakhs)", [9.6e12]) == 1e5


def _bar(d, symbol, close, series="EQ", isin=None):
    return {"exchange": "NSE", "trade_date": d, "symbol": symbol, "series": series,
            "isin": isin, "close": close}


def test_list_rows_use_the_last_session_close(store):
    # 31 Dec 2023 was a Sunday: the list's caps are at the 29 Dec close
    store.upsert_prices(pd.DataFrame([
        _bar(date(2023, 12, 28), "RELIANCE", 2500.0),
        _bar(date(2023, 12, 29), "RELIANCE", 2584.95, isin="INE002A01018"),
        _bar(date(2023, 12, 29), "TCS", 3793.40)]))
    lst = mcap.parse_mcap_list(NEW.read_bytes())
    df = mcap.list_rows(store.con, lst, date(2023, 12, 31)).set_index("symbol")
    assert set(df.index) == {"RELIANCE", "TCS"}  # INFY has no price
    rel = df.loc["RELIANCE"]
    assert rel["trade_date"] == date(2023, 12, 29) and rel["isin"] == "INE002A01018"
    assert rel.shares == pytest.approx(6.7657e9, rel=1e-3)
    assert rel.source == mcap.LIST_SRC and rel.market_cap_cr == pytest.approx(1_748_896, rel=1e-5)


def test_list_before_first_price_uses_next_prev_close(store):
    # prices start on 1 Jan 2020; its prev_close is the 31 Dec 2019 close
    store.upsert_prices(pd.DataFrame([{**_bar(date(2020, 1, 1), "RELIANCE", 1509.0),
                                       "prev_close": 1514.5}]))
    lst = mcap.parse_mcap_list(OLD.read_bytes())
    df = mcap.list_rows(store.con, lst, date(2019, 12, 31))
    assert list(df.symbol) == ["RELIANCE"]
    assert df.trade_date.iloc[0] == date(2019, 12, 31)
    assert df.shares.iloc[0] == round(9597869393720 / 1514.5)


def test_carry_forward_follows_splits_bonuses_and_renames():
    snap = pd.DataFrame({"trade_date": [date(2023, 12, 29)] * 2, "symbol": ["OLDA", "B"],
                         "shares": [1000, 300]})
    actions = pd.DataFrame([
        # the same split copied onto two ISINs counts once
        {"symbol": "OLDA", "ex_date": date(2024, 1, 10), "action_type": "split",
         "adj_factor": 0.2},
        {"symbol": "OLDA", "ex_date": date(2024, 1, 10), "action_type": "split",
         "adj_factor": 0.2},
        {"symbol": "NEWA", "ex_date": date(2024, 1, 20), "action_type": "bonus",
         "adj_factor": 0.5},
        {"symbol": "B", "ex_date": date(2024, 3, 1), "action_type": "bonus",  # after d
         "adj_factor": 0.5},
        {"symbol": "B", "ex_date": date(2023, 12, 1), "action_type": "split",  # before list
         "adj_factor": 0.1}])
    changes = pd.DataFrame([{"old_symbol": "OLDA", "new_symbol": "NEWA",
                             "effective_date": date(2024, 1, 15)}])
    closes = pd.DataFrame({"symbol": ["NEWA", "B"], "series": ["EQ", "BE"],
                           "isin": [None, None], "close": [10.0, 2.0]})
    df = mcap.carry_forward(snap, closes, actions, changes, date(2024, 2, 1)).set_index("symbol")
    assert df.loc["NEWA"].shares == 1000 * 5 * 2
    assert df.loc["NEWA"].market_cap == 100_000.0
    assert df.loc["B"].shares == 300 and df.loc["B"].series == "BE"
    assert set(df.source) == {mcap.CARRIED} and set(df.trade_date) == {date(2024, 2, 1)}


def test_old_table_gets_a_source_column(tmp_path):
    con = duckdb.connect(str(tmp_path / "old.duckdb"))
    con.execute(mcap.SCHEMA.replace(
        "    source VARCHAR,             -- nse_pr_zip | nse_mcap_list | nse_mcap_list_carried\n",
        ""))
    con.execute("INSERT INTO mkt_market_cap (trade_date, symbol, series, shares) "
                "VALUES ('2024-02-01', 'A', 'EQ', 5)")
    mcap.ensure_schema(con)
    assert con.execute("SELECT source FROM mkt_market_cap").fetchall() == [(mcap.SRC,)]
    con.close()


def test_collect_range_offline_lists_then_monthly_rows(tmp_path, monkeypatch):
    from alphaprint.core import config

    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "raw")
    monkeypatch.setattr(mcap, "LIST_FILES", {date(2019, 12, 31): OLD.name,
                                             date(2023, 12, 31): NEW.name})
    for d, path in [(date(2019, 12, 31), OLD), (date(2023, 12, 31), NEW)]:
        save_raw(mcap.LIST_SRC, f"MCAP_{d:%Y-%m-%d}", path.read_bytes(), "xlsx")
    path = tmp_path / "m.duckdb"
    s = Store(path)
    s.upsert_prices(pd.DataFrame([
        {**_bar(date(2020, 1, 1), "RELIANCE", 1509.0), "prev_close": 1514.5},
        _bar(date(2020, 2, 3), "RELIANCE", 1300.0),
        _bar(date(2023, 12, 29), "RELIANCE", 2584.95), _bar(date(2024, 1, 1), "RELIANCE", 2600.0)]))
    s.close()

    stats = mcap.collect_range(date(2020, 1, 1), date(2024, 1, 31), store_path=path,
                               offline=True)
    assert stats["list_files"] == 2 and stats["carried_rows"] >= 3

    con = duckdb.connect(str(path), read_only=True)
    rows = con.execute("SELECT trade_date, source, shares, market_cap FROM mkt_market_cap "
                       "WHERE symbol = 'RELIANCE' ORDER BY trade_date").fetchall()
    con.close()
    got = {r[0]: r for r in rows}
    jan20 = got[date(2020, 1, 1)]
    assert jan20[1] == mcap.CARRIED and jan20[3] == pytest.approx(jan20[2] * 1509.0)
    assert jan20[2] == got[date(2019, 12, 31)][2]  # shares from the Dec 2019 list
    assert got[date(2024, 1, 1)][2] == got[date(2023, 12, 29)][2]  # the newer list wins
    # Feb 2023 onward is past the last price but before the newer list: no close, no row
    assert date(2023, 6, 1) not in got
