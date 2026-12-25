from datetime import date

import pandas as pd

from alphaprint.engine.market import surveillance as sv
from alphaprint.engine.market.ipo import IPO_SCHEMA
from alphaprint.engine.market.report import coverage


def test_coverage_report_runs_on_a_small_store(store):
    store.upsert_prices(pd.DataFrame([
        {"exchange": "NSE", "trade_date": date(2020, 1, 2), "symbol": "A", "series": "EQ",
         "isin": "INE000A01011", "close": 1.0, "delivery_qty": 5},
        {"exchange": "NSE", "trade_date": date(2020, 1, 2), "symbol": "NIFTY 50",
         "series": "IDX", "close": 12000.0}]))
    store.con.execute(sv.SNAPSHOT_SCHEMA)
    store.con.execute(IPO_SCHEMA)
    path = store.path
    store.close()
    text = coverage(path)
    assert "2020:    1 days         1 rows" in text
    assert "index NIFTY 50" in text
