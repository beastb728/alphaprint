from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd
import pytest

from alphaprint.core.http import FetchError, FetchResult
from alphaprint.crypto import tables
from alphaprint.crypto.binance import (
    BinanceCollector,
    _is_complete,
    closed_only,
    contract_expiry,
    parse_funding_csv,
    parse_kline_csv,
    parse_klines_json,
    parse_listing_xml,
    parse_metrics_csv,
)
from alphaprint.crypto.rawio import RawFetcher, find_raw, unzip_single

FIX = Path(__file__).parents[1] / "fixtures" / "crypto"


def _zip(name: str) -> bytes:
    return unzip_single((FIX / name).read_bytes())


def test_parse_klines_json_and_closed_only():
    df = parse_klines_json((FIX / "binance_spot_klines_tail.json").read_bytes())
    assert len(df) == 3
    assert str(df["open_time"].dt.tz) == "UTC"
    assert (df["close_time"] - df["open_time"] == pd.Timedelta(days=1)
            - pd.Timedelta(milliseconds=1)).all()
    # fetched one second after the second candle closed: the third is still open -> dropped
    fetched = df["close_time"].iloc[1].to_pydatetime() + pd.Timedelta(seconds=1)
    kept = closed_only(df, fetched)
    assert len(kept) == 2
    assert kept["close_time"].max() <= pd.Timestamp(fetched)


def test_parse_klines_json_error_payload():
    with pytest.raises(ValueError):
        parse_klines_json(b'{"code": -1121, "msg": "Invalid symbol."}')


def test_closed_only_rejects_naive():
    df = parse_klines_json((FIX / "binance_spot_klines_tail.json").read_bytes())
    with pytest.raises(ValueError):
        closed_only(df, datetime(2026, 1, 1))


def test_spot_archive_microseconds():
    df = parse_kline_csv(_zip("binance_spot_archive_2025-01.zip"))
    assert df["open_time"].iloc[0] == pd.Timestamp("2025-01-01", tz="UTC")
    assert df["close_time"].iloc[0] < pd.Timestamp("2025-01-02", tz="UTC")
    assert df["close"].iloc[0] == pytest.approx(94591.79)


def test_headerless_archive_klines():
    prem = parse_kline_csv(_zip("binance_premium_2020-01.zip"))
    assert prem["open_time"].iloc[0] == pd.Timestamp("2020-01-01", tz="UTC")
    assert abs(prem["close"]).max() < 0.05  # premium index is a small fraction
    cm = parse_kline_csv(_zip("binance_cm_BTCUSD_201225_2020-10.zip"))
    assert cm["open_time"].iloc[0] == pd.Timestamp("2020-10-01", tz="UTC")
    assert cm["close"].iloc[0] == pytest.approx(10789.7)


def test_parse_funding_both_formats():
    old = parse_funding_csv(_zip("binance_funding_2020-01.zip"))
    assert old["funding_time"].iloc[0] == pd.Timestamp("2020-01-01", tz="UTC")
    assert old["rate"].iloc[0] == pytest.approx(-0.00012359)
    assert (old["interval_hours"] == 8).all()
    assert len(old) == 31 * 3
    new = parse_funding_csv(_zip("binance_funding_2026-11.zip"))
    assert new["funding_time"].dt.month.unique().tolist() == [11]


def test_parse_metrics_reduces_to_day_close():
    df = parse_metrics_csv(_zip("binance_metrics_2026-12-20.zip"))
    assert len(df) == 1
    r = df.iloc[0]
    assert r["day"] == date(2026, 12, 20)
    raw = pd.read_csv(__import__("io").BytesIO(_zip("binance_metrics_2026-12-20.zip")))
    latest = raw.loc[pd.to_datetime(raw["create_time"]).idxmax()]  # file is not time-sorted
    assert r["ts"] == pd.Timestamp(latest["create_time"], tz="UTC")
    assert r["ts"].hour == 23
    assert r["oi_base"] == pytest.approx(float(latest["sum_open_interest"]))
    assert r["snapshots"] > 200


def test_parse_listing():
    keys, prefixes, nxt = parse_listing_xml((FIX / "binance_listing_cm_ETHUSD.xml").read_bytes())
    assert "data/futures/cm/monthly/klines/ETHUSD_200925/" in prefixes
    assert nxt is None
    keys, _, nxt = parse_listing_xml((FIX / "binance_listing_truncated.xml").read_bytes())
    assert len(keys) == 4 and nxt == keys[-1]


def test_contract_expiry_and_completeness():
    assert contract_expiry("BTCUSDT_261225") == datetime(2026, 12, 25, 8, tzinfo=UTC)
    assert contract_expiry("BTCUSD_200925") == datetime(2020, 9, 25, 8, tzinfo=UTC)
    assert contract_expiry("BTCUSD_PERP") is None
    today = date(2026, 12, 25)
    assert _is_complete("x/BTCUSDT-fundingRate-2026-11.zip", today)
    assert not _is_complete("x/BTCUSDT-fundingRate-2026-12.zip", today)
    assert _is_complete("x/BTCUSDT-metrics-2026-12-24.zip", today)
    assert not _is_complete("x/BTCUSDT-metrics-2026-12-25.zip", today)


class FakeFetcher:
    def __init__(self, responses: dict[str, bytes]):
        self.responses = responses
        self.calls: list[str] = []

    def get(self, url, *, params=None, headers=None, referer=None):
        self.calls.append(url)
        for key, content in self.responses.items():
            if key in url:
                return FetchResult(url=url, status=200, content=content, headers={})
        raise FetchError(url, 404)


def test_rawfetcher_saves_logs_and_reuses(store, raw_root):
    fake = FakeFetcher({"a.zip": b"hello"})
    rf = RawFetcher(store, fake, raw_root=raw_root)
    got = rf.get("src", "k1", "https://x/a.zip", "zip")
    assert got.content == b"hello" and not got.from_cache
    assert find_raw("src", "k1", "zip", raw_root) is not None
    again = rf.get("src", "k1", "https://x/a.zip", "zip", reuse=True)
    assert again.from_cache and len(fake.calls) == 1
    missing = rf.get("src", "k2", "https://x/b.zip", "zip")
    assert missing.content is None
    log = store.con.execute("SELECT status FROM fetch_log ORDER BY fetched_at").fetchall()
    assert [r[0] for r in log] == ["ok", "missing"]
    offline = RawFetcher(store, FakeFetcher({}), raw_root=raw_root, offline=True)
    assert offline.get("src", "k1", "https://x/a.zip", "zip").content == b"hello"


def test_spot_collector_drops_open_candle(store, raw_root):
    day = 86_400_000
    t0 = int(datetime(2021, 1, 1, tzinfo=UTC).timestamp() * 1000)
    future = int(datetime(2099, 1, 1, tzinfo=UTC).timestamp() * 1000)
    rows = [[t, "1", "2", "0.5", "1.5", "10", t + day - 1, "15", 5, "4", "6", "0"]
            for t in (t0, t0 + day)]
    rows.append([future, "1", "2", "0.5", "1.5", "10", future + day - 1, "15", 5, "4", "6", "0"])
    rf = RawFetcher(store, FakeFetcher({"klines": json.dumps(rows).encode()}),
                    raw_root=raw_root)
    bn = BinanceCollector(store, rf, log=lambda m: None)
    # `collect` reads the last stored candle and then upserts: on duckdb 2.0 a lingering
    # fetchone() result makes the next register() fail, so this sequence must work
    assert bn.last_open_time("spot", "BTCUSDT") is None
    n = bn.spot_klines("BTC", date(2021, 1, 1), end=datetime(2021, 1, 3, tzinfo=UTC))
    assert n == 2
    assert bn.last_open_time("spot", "BTCUSDT") is not None
    assert bn.spot_klines("BTC", date(2021, 1, 1), end=datetime(2021, 1, 3, tzinfo=UTC)) == 2
    got = tables.read(store, "SELECT * FROM cx_klines_daily ORDER BY open_time")
    assert list(got["symbol"].unique()) == ["BTCUSDT"]
    assert (pd.to_datetime(got["close_time"], utc=True) < pd.Timestamp("2021-01-03",
                                                                       tz="UTC")).all()
