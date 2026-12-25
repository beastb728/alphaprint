from datetime import date
from pathlib import Path

import pytest

from alphaprint.engine.market import prices
from alphaprint.engine.market.common import unzip_first

FIX = Path(__file__).parents[2] / "fixtures" / "engine" / "market"


def _old():
    return prices.parse_bhavcopy_old(unzip_first((FIX / "cm02JAN2020bhav.csv.zip").read_bytes()))


def _udiff():
    raw = unzip_first((FIX / "BhavCopy_NSE_CM_0_0_0_20241224_F_0000.csv.zip").read_bytes())
    return prices.parse_bhavcopy_udiff(raw)


def test_urls_switch_format_on_udiff_start():
    assert prices.bhavcopy_url(date(2024, 7, 5)).endswith(
        "/content/historical/EQUITIES/2024/JUL/cm05JUL2024bhav.csv.zip")
    assert prices.bhavcopy_url(date(2024, 7, 8)).endswith(
        "/content/cm/BhavCopy_NSE_CM_0_0_0_20240708_F_0000.csv.zip")
    assert prices.delivery_url(date(2020, 1, 2)).endswith("sec_bhavdata_full_02012020.csv")


def test_old_bhavcopy_parses_and_keeps_equity_series_only():
    df = _old()
    rel = df[df.symbol == "RELIANCE"].iloc[0]
    assert rel["isin"] == "INE002A01018"
    assert rel.trade_date == date(2020, 1, 2)
    assert (rel.open, rel.high, rel.low, rel.close, rel.prev_close) == (
        1512, 1540.95, 1512, 1535.3, 1509.6)
    assert rel.volume == 8096561 and rel.trades == 151727
    assert rel.turnover == pytest.approx(12394709675.75)
    series = set(df.series)
    assert {"EQ", "BE", "BZ", "SM", "ST", "IV", "RR"} <= series
    assert "E1" in series  # TATASTEEL partly paid shares (IN9 ISIN)
    assert not {"GB", "N1"} & series  # gold bonds and NCDs dropped


def test_udiff_parses_same_shape():
    df = _udiff()
    rel = df[df.symbol == "RELIANCE"].iloc[0]
    assert rel.trade_date == date(2024, 12, 24)
    assert rel["isin"] == "INE002A01018"
    assert rel.close > 0 and rel.volume > 0
    series = set(df.series)
    assert {"EQ", "BE", "BZ", "SM", "ST", "RR", "E1"} <= series
    assert not {"GB", "P1"} & series  # gold bonds, preference shares dropped
    assert "SIKKO-RE" in set(df.symbol)  # rights entitlements trade in BE
    assert list(df.columns) == list(_old().columns)


def test_delivery_merge_on_symbol_series():
    bhav = _old()
    deliv = prices.parse_delivery((FIX / "sec_bhavdata_full_02012020.csv").read_bytes())
    df = prices.merge_prices(bhav, deliv)
    rel = df[df.symbol == "RELIANCE"].iloc[0]
    assert rel.delivery_qty == 3386321
    assert rel.delivery_pct == pytest.approx(41.82)
    abb = df[(df.symbol == "ABB") & (df.series == "BE")].iloc[0]
    assert abb.delivery_qty is None or str(abb.delivery_qty) == "<NA>"  # '-' kept as NULL
    assert len(df) == len(bhav)


def test_delivery_only_day_falls_back_to_delivery_rows():
    deliv = prices.parse_delivery((FIX / "sec_bhavdata_full_24122024.csv").read_bytes())
    df = prices.merge_prices(None, deliv)
    assert set(df.series) <= prices.EQUITY_SERIES
    assert df["isin"].isna().all()
    inf = df[df.symbol == "INFY"].iloc[0]
    assert inf.turnover > 1e8  # lakhs converted to rupees


def test_upsert_into_store_and_offline_reparse(store, tmp_path, monkeypatch):
    """collect_range re-parses from the raw cache without any network."""
    from alphaprint.core import config
    from alphaprint.core.raw import save_raw

    raw_root = tmp_path / "raw"
    monkeypatch.setattr(config, "RAW_DIR", raw_root)
    save_raw(prices.SRC_BHAV, "2020-01-02", (FIX / "cm02JAN2020bhav.csv.zip").read_bytes(), "zip",
             root=raw_root)
    save_raw(prices.SRC_DELIV, "2020-01-02",
             (FIX / "sec_bhavdata_full_02012020.csv").read_bytes(), "csv", root=raw_root)
    path = store.path
    store.close()
    stats = prices.collect_range(date(2020, 1, 1), date(2020, 1, 3), store_path=path,
                                 offline=True, progress=lambda *_: None)
    assert stats["loaded"] == 1
    from alphaprint.core.store import Store

    with Store(path) as s:
        df = s.prices(date(2020, 1, 1), date(2020, 1, 3), symbols=["RELIANCE"])
        assert len(df) == 1 and df.iloc[0].delivery_qty == 3386321
        assert s.con.execute("SELECT count(*) FROM fetch_log").fetchone()[0] == 0  # cache hits


def test_fetch_raw_survives_raw_curl_errors(tmp_path, monkeypatch):
    from curl_cffi.curl import CurlError

    from alphaprint.engine.market import common

    monkeypatch.setattr(common, "shared_pace", lambda url: None)
    monkeypatch.setattr(common.time, "sleep", lambda s: None)

    class Boom:
        _nse_warm = True
        calls = 0

        def get(self, url):
            Boom.calls += 1
            raise CurlError("timed out")

    log: list[dict] = []
    res = common.fetch_raw(Boom(), "src", "k", "https://www.nseindia.com/x", "json",
                           common.RawCache("src", tmp_path), log, root=tmp_path)
    assert res.content is None and res.status == common.ERROR and Boom.calls == 2
    assert log[0]["status"] == "error" and "network" in log[0]["error"]


def test_delivery_file_served_as_xlsx():
    """8 Aug 2022: NSE served sec_bhavdata_full_08082022.csv as an Excel workbook."""
    df = prices.parse_delivery((FIX / "sec_bhavdata_full_08082022_xlsx.csv").read_bytes())
    assert len(df) == 4
    m = df[df.symbol == "20MICRONS"].iloc[0]
    assert m.trade_date == date(2022, 8, 8) and m.delivery_qty == 571768
    assert m.delivery_pct == pytest.approx(33.89) and m.turnover == pytest.approx(1891.62e5)


def test_two_digit_year_in_republished_bhavcopy():
    raw = (b"SYMBOL,SERIES,OPEN,HIGH,LOW,CLOSE,LAST,PREVCLOSE,TOTTRDQTY,TOTTRDVAL,TIMESTAMP,"
           b"TOTALTRADES,ISIN,\nINFY,EQ,1,2,1,2,2,1,10,20,13-Jul-20,3,INE009A01021,\n")
    df = prices.parse_bhavcopy_old(raw)
    assert df.iloc[0].trade_date == date(2020, 7, 13)
