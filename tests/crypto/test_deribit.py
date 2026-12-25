from __future__ import annotations

import json
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from alphaprint.crypto.deribit import (
    call_delta,
    expiry_rr,
    parse_dvol,
    parse_funding,
    parse_instrument,
    parse_trades,
    skew_from_book,
    skew_from_trades,
)

FIX = Path(__file__).parents[1] / "fixtures" / "crypto"


def test_parse_instrument():
    cur, exp, k, cp = parse_instrument("BTC-27DEC24-100000-C")
    assert (cur, k, cp) == ("BTC", 100000.0, "C")
    assert exp == datetime(2024, 12, 27, 8, tzinfo=UTC)
    assert parse_instrument("BTC-PERPETUAL") is None
    assert parse_instrument("ETH-5JAN27-3400-P")[1] == datetime(2027, 1, 5, 8, tzinfo=UTC)


def test_call_delta_basics():
    assert call_delta(100, 100, 50, 30 / 365) == pytest.approx(0.5, abs=0.03)
    assert call_delta(100, 150, 50, 30 / 365) < 0.1
    assert call_delta(100, 70, 50, 30 / 365) > 0.9
    assert math.isnan(call_delta(100, 100, 0, 0.1))


def _synthetic_chain(now: datetime, put_premium: float) -> list[dict]:
    """IV rises linearly as the strike falls: puts dearer than calls by design."""
    rows = []
    for days in (20, 45):
        exp = now + timedelta(days=days)
        tag = f"{exp.day}{exp.strftime('%b').upper()}{exp:%y}"
        for k in range(60_000, 140_001, 2_500):
            iv = 50 + put_premium * (100_000 - k) / 20_000
            for cp in ("C", "P"):
                rows.append({"instrument_name": f"BTC-{tag}-{k}-{cp}", "mark_iv": iv,
                             "underlying_price": 100_000.0})
    return rows


def test_skew_from_book_sign_and_tenor():
    now = datetime(2026, 6, 1, 8, tzinfo=UTC)
    neg = skew_from_book(_synthetic_chain(now, 5.0), now)
    assert neg is not None and neg["rr25"] < -2 and neg["tenor_days"] == 30.0
    flat = skew_from_book(_synthetic_chain(now, 0.0), now)
    assert flat["rr25"] == pytest.approx(0.0, abs=1e-9)
    assert flat["atm_iv"] == pytest.approx(50.0)


def test_skew_from_recorded_book():
    data = json.loads((FIX / "deribit_book_btc_trim.json").read_bytes())
    as_of = datetime.fromtimestamp(data["usIn"] / 1e6, tz=UTC)
    est = skew_from_book(data["result"], as_of)
    assert est is not None
    assert 20 < est["iv_put25"] < 200 and 20 < est["iv_call25"] < 200
    assert -30 < est["rr25"] < 30
    assert est["tenor_days"] == 30.0


def test_expiry_rr_needs_both_wings():
    pts = pd.DataFrame({"cdelta": [0.1, 0.2, 0.3], "iv": [50, 51, 52]})
    assert math.isnan(expiry_rr(pts)["rr25"])


def test_skew_from_recorded_trades():
    trades, more = parse_trades((FIX / "deribit_trades_2025-06-02_23h.json").read_bytes())
    assert not more and len(trades) > 50
    est = skew_from_trades(trades)
    assert est is not None
    assert est["n_calls"] >= 3 and est["n_puts"] >= 3
    assert 10 <= est["tenor_days"] <= 60
    assert -30 < est["rr25"] < 30


def test_skew_from_trades_too_few():
    assert skew_from_trades([]) is None


def test_parse_dvol_drops_open_candle():
    content = (FIX / "deribit_dvol_tail.json").read_bytes()
    rows = json.loads(content)["result"]["data"]
    opened = datetime.fromtimestamp(rows[-1][0] / 1000, tz=UTC)
    df, _ = parse_dvol(content, "BTC", opened + timedelta(hours=6))
    assert (df["close_time"] <= pd.Timestamp(opened + timedelta(hours=6))).all()
    old, _ = parse_dvol((FIX / "deribit_dvol_2023.json").read_bytes(), "BTC",
                        datetime(2026, 1, 1, tzinfo=UTC))
    assert len(old) == 5
    assert (old["close_time"] - old["open_time"] == pd.Timedelta(days=1)).all()


def test_parse_funding():
    df = parse_funding((FIX / "deribit_funding.json").read_bytes(), "BTC-PERPETUAL")
    assert len(df) >= 4
    assert (df["interval_hours"] == 1.0).all()
    assert df["funding_time"].diff().dropna().eq(pd.Timedelta(hours=1)).all()


class _WindowFetcher:
    """Returns no trades for the last hour of the day and the recorded sample before it."""

    def __init__(self, sample: bytes):
        self.sample = sample
        self.windows: list[tuple[int, int]] = []

    def get(self, url, *, params=None, headers=None, referer=None):
        from alphaprint.core.http import FetchResult

        s, e = params["start_timestamp"], params["end_timestamp"]
        self.windows.append((s, e))
        thin = e - s == 3_600_000
        body = (b'{"jsonrpc":"2.0","result":{"trades":[],"has_more":false}}' if thin
                else self.sample)
        return FetchResult(url=url, status=200, content=body, headers={})


def test_skew_day_widens_thin_window(store, raw_root):
    from datetime import date

    from alphaprint.crypto.deribit import DeribitCollector
    from alphaprint.crypto.rawio import RawFetcher

    fake = _WindowFetcher((FIX / "deribit_trades_2025-06-02_23h.json").read_bytes())
    dc = DeribitCollector(store, RawFetcher(store, fake, raw_root=raw_root), log=lambda m: None)
    assert dc.skew_history("BTC", date(2025, 6, 2), date(2025, 6, 2)) == 1
    day_end = datetime(2025, 6, 3, tzinfo=UTC)
    assert [e for _, e in fake.windows] == [int(day_end.timestamp() * 1000),
                                            int((day_end - timedelta(hours=1)).timestamp() * 1000)]
    row = store.con.execute("SELECT method, as_of FROM cx_options_skew").fetchall()
    assert row[0][0] == "trades_4h" and row[0][1] == day_end
    # a second pass skips the day; a refresh recomputes it from raw without the network
    assert dc.skew_history("BTC", date(2025, 6, 2), date(2025, 6, 2)) == 0
    n_calls = len(fake.windows)
    assert dc.skew_history("BTC", date(2025, 6, 2), date(2025, 6, 2), refresh=True) == 1
    assert len(fake.windows) == n_calls
    assert store.con.execute("SELECT count(*) FROM cx_options_skew").fetchall()[0][0] == 1
