from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from alphaprint.engine.market import corpactions as ca

FIX = Path(__file__).parents[2] / "fixtures" / "engine" / "market"


def _df():
    return ca.parse_actions((FIX / "corporate_actions_sample.json").read_bytes(), "u")


def _row(df, symbol, action):
    sel = df[(df.symbol == symbol) & (df.action_type == action)]
    assert len(sel) == 1, (symbol, action, df[df.symbol == symbol])
    return sel.iloc[0]


@pytest.mark.parametrize("subject,expected", [
    ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share",
     [("split", 0.2, None)]),
    ("FACE VALUE SPLIT (SUB-DIVISION) - FROM RS 10/- PER SHARE TO RE 1/- PER SHARE",
     [("split", 0.1, None)]),
    ("Consolidation Of Shares From Re 1/- Per Share To Rs 10/- Per Share", [("split", 10, None)]),
    ("Bonus 1:1", [("bonus", 0.5, None)]),
    ("Bonus 3:4", [("bonus", 4 / 7, None)]),
    ("Bonus 1:2", [("bonus", 2 / 3, None)]),
    ("Annual General Meeting/Dividend - Rs 3.50 Per Share", [("dividend", None, 3.5)]),
    ("Interim Dividend - Re 0.50 Per Share", [("dividend", None, 0.5)]),
    ("Rights 10:51 @ Premium Rs 3/-", [("rights", None, 3.0)]),
    ("Buy Back", [("buyback", None, None)]),
    ("Demerger", [("other", None, None)]),
    ("Annual General Meeting", []),
])
def test_classify(subject, expected):
    got = [(a["action_type"], a["adj_factor"], a["amount"]) for a in ca.classify(subject)]
    assert len(got) == len(expected)
    for (t, f, amt), (et, ef, eamt) in zip(got, expected, strict=True):
        assert t == et and amt == eamt
        assert (f is None and ef is None) or f == pytest.approx(ef)


def test_parse_sample_known_splits_and_bonuses():
    df = _df()
    irctc = _row(df, "IRCTC", "split")
    assert irctc.ex_date == date(2021, 10, 28) and irctc.adj_factor == pytest.approx(0.2)
    assert irctc["isin"] == "INE335Y01012"  # pre-split ISIN, as NSE reports it
    assert _row(df, "SRF", "bonus").adj_factor == pytest.approx(0.2)  # 4:1
    assert _row(df, "FILATFASH", "split").adj_factor == pytest.approx(0.2)  # Rs 5 -> Re 1
    assert _row(df, "BRITANNIA", "dividend").amount == 73.5
    assert not (df.symbol.str.endswith("GS2029")).any()  # govt securities dropped
    assert not (df.symbol == "UGROCAP").any()  # AGM only: not an action
    # PIT: no broadcast date on the mainboard feed -> evening before the ex-date
    assert irctc.first_public_at.isoformat() == "2021-10-27T20:00:00+05:30"


def test_same_day_dividends_are_summed():
    r = _row(_df(), "TWODIV", "dividend")
    assert r.amount == 7.0 and "Special" in r.description


def test_unit_distribution_not_double_counted():
    assert _row(_df(), "PGINVIT", "dividend").amount == 3.0


def test_sme_scrip_codes_resolved_by_symbol(store):
    df = _df()
    walpar = _row(df, "WALPAR", "bonus")
    assert walpar["isin"] == "?WALPAR"
    store.upsert_prices(pd.DataFrame([{
        "exchange": "NSE", "trade_date": date(2024, 8, 13), "symbol": "WALPAR", "series": "SM",
        "isin": "INE0OLI01018", "close": 100.0}]))
    out = ca.resolve_isins(df, store)
    assert _row(out, "WALPAR", "bonus")["isin"] == "INE0OLI01018"
    assert "CELLECOR" not in set(out.symbol)  # unresolved -> dropped


def test_rights_factor_and_isin_linking(store):
    assert ca.rights_factor("1:4", 6.0, 1.0, 17.0) == pytest.approx((4 * 17 + 7) / 5 / 17)
    assert ca.rights_factor("1:1", 50.0, 10.0, 40.0) == 1.0  # issue above market
    # split under the new ISIN: older bars under the old ISIN must still be adjusted
    store.upsert_prices(pd.DataFrame([
        {"exchange": "NSE", "trade_date": date(2021, 10, 27), "symbol": "X", "series": "EQ",
         "isin": "INE000A01011", "close": 1000.0, "volume": 10},
        {"exchange": "NSE", "trade_date": date(2021, 10, 28), "symbol": "X", "series": "EQ",
         "isin": "INE000A01029", "close": 200.0, "volume": 50},
    ]))
    store.upsert_corporate_actions(pd.DataFrame([{
        "isin": "INE000A01029", "symbol": "X", "ex_date": date(2021, 10, 28),
        "action_type": "split", "adj_factor": 0.2}]))
    assert ca.link_isins(store) == 1
    adj = store.prices(date(2021, 10, 1), date(2021, 10, 31), symbols=["X"], adjusted=True)
    assert list(adj.close) == pytest.approx([200.0, 200.0])
    assert list(adj.volume) == [50, 50]


def test_resolve_then_upsert_on_one_connection(store):
    """duckdb 2.0.1: an undrained result breaks the next register(); resolve_isins drains."""
    store.upsert_prices(pd.DataFrame([{
        "exchange": "NSE", "trade_date": date(2024, 8, 13), "symbol": "WALPAR", "series": "SM",
        "isin": "INE0OLI01018", "close": 100.0}]))
    df = ca.resolve_isins(_df(), store)
    assert store.upsert_corporate_actions(df) > 0
    assert ca.link_isins(store) >= 0
    assert store.upsert_corporate_actions(df) > 0
