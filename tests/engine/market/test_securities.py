from datetime import date
from pathlib import Path

import pandas as pd

from alphaprint.engine.market import securities as sec

FIX = Path(__file__).parents[2] / "fixtures" / "engine" / "market"


def test_equity_lists():
    main = sec.parse_equity_list((FIX / "EQUITY_L.csv").read_bytes())
    rel = main[main.symbol == "RELIANCE"].iloc[0]
    assert rel["isin"] == "INE002A01018" and rel.listed_on == date(1995, 11, 29)
    assert rel.face_value == 10 and rel["name"] == "Reliance Industries Limited"
    sme = sec.parse_equity_list((FIX / "SME_EQUITY_L.csv").read_bytes())
    assert sme.iloc[0].listed_on == date(2026, 12, 24)  # two-digit year
    assert set(sme.series) == {"ST"}


def test_symbol_and_name_changes():
    ch = sec.parse_symbol_changes((FIX / "symbolchange.csv").read_bytes())
    z = ch[ch.old_symbol == "ZOMATO"].iloc[0]
    assert z.new_symbol == "ETERNAL" and z.effective_date == date(2025, 4, 9)
    nm = sec.parse_name_changes((FIX / "namechange.csv").read_bytes())
    assert nm[nm.symbol == "ETERNAL"].iloc[0].old_name == "Zomato Limited"


def _bars(rows):
    return pd.DataFrame([{"exchange": "NSE", "series": "EQ", "close": 1.0, **r} for r in rows])


def test_delisted_and_symbol_history_from_prices(store):
    store.upsert_prices(_bars([
        {"trade_date": date(2024, 1, 2), "symbol": "ZOMATO", "isin": "INE758T01015"},
        {"trade_date": date(2025, 4, 8), "symbol": "ZOMATO", "isin": "INE758T01015"},
        {"trade_date": date(2025, 4, 9), "symbol": "ETERNAL", "isin": "INE758T01015"},
        {"trade_date": date(2026, 12, 24), "symbol": "ETERNAL", "isin": "INE758T01015"},
        {"trade_date": date(2024, 1, 2), "symbol": "GONECO", "isin": "INE000G01011"},
        {"trade_date": date(2024, 6, 28), "symbol": "GONECO", "isin": "INE000G01011"},
        {"trade_date": date(2026, 12, 24), "symbol": "RELIANCE", "isin": "INE002A01018"},
    ]))
    gone, hist = sec.derive_from_prices(store, listed={"INE002A01018", "INE758T01015"})
    assert list(gone["isin"]) == ["INE000G01011"]
    assert gone.iloc[0].delisted_on == date(2024, 6, 28)
    eternal = hist[hist["isin"] == "INE758T01015"].set_index("symbol")
    assert eternal.loc["ZOMATO", "valid_to"] == date(2025, 4, 8)
    assert eternal.loc["ETERNAL", "valid_to"] is None  # still trading
    changes = sec.parse_symbol_changes((FIX / "symbolchange.csv").read_bytes())
    full = sec.build_symbol_history(store, changes)
    assert len(full) == len(hist)  # the 2025 change is already inside price coverage
