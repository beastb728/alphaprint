from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from alphaprint.engine.market import indices, mcap

FIX = Path(__file__).parents[2] / "fixtures" / "engine" / "market"


def test_index_history_rows_for_backtest(store):
    df = indices.parse((FIX / "index_history_nifty50.json").read_bytes())
    assert set(df.symbol) == {"NIFTY 50"} and set(df.series) == {"IDX"}
    assert df["isin"].isna().all()
    row = df[df.trade_date == date(2020, 4, 13)].iloc[0]
    assert row.close == 8993.85 and row.turnover == pytest.approx(26749.06e7)
    store.upsert_prices(df)
    got = store.prices(date(2020, 4, 1), date(2020, 4, 30), symbols=["NIFTY 50"])
    assert len(got) == len(df)
    assert "symbol=NIFTY%2050" not in indices.url("NIFTY 50", date(2020, 1, 1),
                                                  date(2020, 1, 31))


def test_mcap_from_press_zip():
    df = mcap.parse_pr_zip((FIX / "PR241224_mcap_only.zip").read_bytes())
    rel = df[df.symbol == "RELIANCE"].iloc[0]
    assert rel.trade_date == date(2024, 12, 24)
    assert rel.shares > 1.3e10 and rel.market_cap_cr == pytest.approx(rel.market_cap / 1e7)
    assert rel.market_cap == pytest.approx(rel.shares * rel.close, rel=1e-3)


def test_sample_dates_use_first_loaded_session(store):
    store.upsert_prices(pd.DataFrame([
        {"exchange": "NSE", "trade_date": date(2020, 1, 1), "symbol": "A", "series": "EQ",
         "close": 1.0},
        {"exchange": "NSE", "trade_date": date(2020, 1, 2), "symbol": "A", "series": "EQ",
         "close": 1.0}]))
    assert mcap.sample_dates(store, date(2020, 1, 1), date(2020, 2, 28)) == [
        date(2020, 1, 1), date(2020, 2, 3)]  # Feb 1 2020 is a Saturday: next weekday
