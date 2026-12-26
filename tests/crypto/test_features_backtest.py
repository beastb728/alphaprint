from __future__ import annotations

from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from alphaprint.core.models import SignalKind, SignalOutput
from alphaprint.crypto import tables
from alphaprint.crypto.backtest import (
    BacktestConfig,
    _Book,
    _fy,
    load_prices,
    run_backtest,
    split_segments,
)
from alphaprint.crypto.features import _day, basis_series, compute_features, funding_series


def ts(s: str) -> pd.Timestamp:
    return pd.Timestamp(s, tz="UTC")


# -- features ------------------------------------------------------------------------------------
def test_day_of_stamp_at_midnight_is_previous_day():
    s = pd.Series([ts("2024-01-02 00:00"), ts("2024-01-01 23:59:59.999"), ts("2024-01-02 08:00")])
    assert _day(s).tolist() == [date(2024, 1, 1), date(2024, 1, 1), date(2024, 1, 2)]


def _kl(rows):
    return pd.DataFrame(rows, columns=["market", "symbol", "close_time", "close"])


def test_basis_annualised_and_contract_choice():
    close = ts("2024-01-01 23:59:59.999")
    kl = _kl([
        ("spot", "BTCUSDT", close, 100.0),
        # USD-M contract 73 days out (from 2024-01-01 close to 2024-03-15 08:00 ~ 73.3 days)
        ("um", "BTCUSDT_240315", close, 101.0),
        ("cm", "BTCUSD_240315", close, 105.0),  # same expiry, COIN-M: USD-M preferred
        ("um", "BTCUSDT_240112", close, 100.5),  # under 30 days: skipped
    ])
    s = basis_series(kl, "BTC")
    dte = (datetime(2024, 3, 15, 8, tzinfo=UTC) - close.to_pydatetime()).total_seconds() / 86400
    assert s.loc[date(2024, 1, 1)] == pytest.approx(0.01 * 365 / dte)


def test_funding_annualised_and_deribit_fill():
    rows = []
    for d in pd.date_range("2024-01-01", periods=10, freq="D", tz="UTC"):
        for h in (0, 8, 16):
            rows.append(("binance", "BTCUSDT", d + pd.Timedelta(hours=h), 8.0, 0.0001))
        for h in range(24):
            rows.append(("deribit", "BTC-PERPETUAL", d + pd.Timedelta(hours=h), 1.0, 0.000002))
    # one more Deribit day after Binance history ends (the unarchived month)
    for h in range(24):
        rows.append(("deribit", "BTC-PERPETUAL", ts("2024-01-11") + pd.Timedelta(hours=h), 1.0,
                     0.000002))
    fu = pd.DataFrame(rows, columns=tables.FUNDING_COLUMNS)
    s = funding_series(fu, "BTC")
    assert s.loc[date(2024, 1, 1)] == pytest.approx(0.0001 * 3 * 365)
    # Deribit's day is shifted by the median Binance - Deribit gap: equals Binance's level
    assert s.loc[date(2024, 1, 11)] == pytest.approx(0.0001 * 3 * 365)


def test_compute_features_available_at():
    close = ts("2024-01-01 23:59:59.999")
    kl = _kl([("spot", "BTCUSDT", close, 100.0), ("um", "BTCUSDT_240315", close, 101.0)])
    empty = pd.DataFrame()
    f = compute_features(kl, empty, empty, empty, empty)
    assert f["available_at"].iloc[0] == ts("2024-01-02")
    assert np.isfinite(f["btc_basis_ann"].iloc[0])


def test_compute_features_mixed_day_types(store):
    """Open interest comes back from DuckDB with Timestamp days, the rest with dates."""
    close = ts("2024-01-01 23:59:59.999")
    kl = _kl([("spot", "BTCUSDT", close, 100.0), ("um", "BTCUSDT_240315", close, 101.0)])
    tables.upsert(store, "cx_open_interest", pd.DataFrame({
        "venue": ["binance"], "symbol": ["BTCUSDT"], "day": [date(2024, 1, 1)],
        "ts": [ts("2024-01-01 23:55")], "oi_value": [5e9]}))
    oi = tables.read(store, "SELECT symbol, day, oi_value FROM cx_open_interest")
    empty = pd.DataFrame()
    f = compute_features(kl, empty, empty, empty, oi)
    assert len(f) == 1 and f["day"].iloc[0] == date(2024, 1, 1)
    assert f["btc_oi_value"].iloc[0] == 5e9 and np.isfinite(f["btc_basis_ann"].iloc[0])


# -- backtest helpers ----------------------------------------------------------------------------
def test_fy():
    assert _fy(date(2024, 3, 31)) == 2023 and _fy(date(2024, 4, 1)) == 2024


def test_split_segments_reused_ticker():
    d1 = pd.date_range("2022-01-01", periods=5, freq="D").date
    d2 = pd.date_range("2022-09-01", periods=3, freq="D").date
    p = pd.DataFrame({"asset": "LUNA", "day": list(d1) + list(d2), "open": 1.0, "close": 1.0,
                      "quote_volume": 1.0})
    out = split_segments(p)
    assert out.groupby("asset").size().to_dict() == {"LUNA": 5, "LUNA#2": 3}


def test_book_tax_no_loss_setoff_and_tds():
    cfg = BacktestConfig(fee_rate=0.0, slippage=0.0)
    b = _Book(cfg, ["A", "B"])
    d = date(2024, 6, 1)
    b.buy("A", 100, 100.0, d, "t")
    b.buy("B", 100, 100.0, d, "t")
    b.sell("A", 100, 50.0, d, "t")  # loss of 5,000: ignored
    b.sell("B", 100, 150.0, d, "t")  # gain of 5,000: taxed
    assert b.tax_liab[2024] == pytest.approx(0.3 * 5_000)
    assert b.tds[2024] == pytest.approx(0.01 * (5_000 + 15_000))
    paid = b.settle_year(2024, date(2025, 4, 1))
    assert paid == pytest.approx(1_500 - 200)


def test_book_fifo_and_refund():
    cfg = BacktestConfig(fee_rate=0.0, slippage=0.0, refund_lag_days=10)
    b = _Book(cfg, ["A"])
    b.buy("A", 1, 100.0, date(2024, 5, 1), "t")
    b.buy("A", 1, 200.0, date(2024, 5, 2), "t")
    b.sell("A", 1, 150.0, date(2024, 5, 3), "t")  # FIFO: against the 100 lot -> gain 50
    assert b.trades[-1]["gain"] == pytest.approx(50.0)
    b.sell("A", 1, 150.0, date(2024, 5, 4), "t")  # against the 200 lot -> loss
    cash_before = b.cash
    assert b.settle_year(2024, date(2025, 4, 1)) == pytest.approx(15.0 - 3.0)
    c = _Book(cfg, ["A"])
    c.buy("A", 1, 100.0, date(2024, 5, 1), "t")
    c.sell("A", 1, 50.0, date(2024, 5, 2), "t")  # loss only: all TDS comes back
    assert c.settle_year(2024, date(2025, 4, 1)) == 0.0
    cash = c.cash
    c.collect_refunds(date(2025, 4, 5))
    assert c.cash == cash
    c.collect_refunds(date(2025, 4, 11))
    assert c.cash == pytest.approx(cash + 0.5)
    assert cash_before > 0


# -- backtest runs on synthetic prices -----------------------------------------------------------
ALTS = tuple(f"A{i}" for i in range(10))


def _prices(n=200, start="2021-01-01", paths=None) -> pd.DataFrame:
    days = pd.date_range(start, periods=n, freq="D").date
    rows = []
    for k, a in enumerate(("BTC", "ETH") + ALTS):
        path = (paths or {}).get(a)
        for i, d in enumerate(days):
            px = path[i] if path is not None else 100.0
            rows.append({"asset": a, "day": d, "open": px, "close": px,
                         "quote_volume": 1e9 - k * 1e6})
    return pd.DataFrame(rows)


def _cfg(**kw) -> BacktestConfig:
    return BacktestConfig(alts=ALTS, min_history_days=10, **kw)


def test_flat_prices_lose_only_costs():
    r = run_backtest(_prices(), [], _cfg(), date(2021, 1, 1))
    eq = r.daily["equity"]
    assert eq.iloc[0] == pytest.approx(1_000_000)
    assert eq.iloc[-1] < 1_000_000 and eq.iloc[-1] > 990_000
    assert r.summary["tax_paid"] == 0
    assert r.daily["gross"].iloc[-1] == pytest.approx(1.0, abs=0.02)
    assert r.daily["sleeve_n"].iloc[-1] == 8


def test_buy_and_hold_after_tax():
    n = 120
    path = np.linspace(100, 200, n)
    prices = _prices(n=n, paths={"BTC": path})
    cfg = _cfg(fee_rate=0.0, slippage=0.0, static_weights={"BTC": 1.0})
    r = run_backtest(prices, [], cfg, date(2021, 1, 1))
    qty = 1_000_000 / path[1]  # bought at day 1's open
    final = qty * path[-1]
    assert r.summary["final_equity"] == pytest.approx(final)
    gain = final - 1_000_000
    assert r.summary["after_tax_value"] == pytest.approx(final - 0.3 * gain)


def test_veto_excludes_and_exits_alt():
    prices = _prices()
    veto = SignalOutput("S7", SignalKind.VETO, datetime(2021, 3, 1, tzinfo=UTC), "test",
                        symbol="A0", expires_at=datetime(2021, 5, 1, tzinfo=UTC))
    r = run_backtest(prices, [veto], _cfg(), date(2021, 1, 1))
    t = r.trades
    exits = t[(t["asset"] == "A0") & (t["side"] == "sell")]
    assert not exits.empty
    # decided at the close of 2021-02-28 (the veto's as_of is 2021-03-01 00:00), filled at the
    # next open, never earlier
    assert exits["day"].min() == date(2021, 3, 1)
    held = t[(t["asset"] == "A0") & (t["day"] > date(2021, 3, 1)) & (t["day"] < date(2021, 5, 1))]
    assert held.empty
    off = run_backtest(prices, [veto], replace(_cfg(), use_s7=False), date(2021, 1, 1))
    assert off.trades[(off.trades["asset"] == "A0") & (off.trades["side"] == "sell")].empty


def test_throttle_scales_exposure():
    prices = _prices()
    sigs = [SignalOutput("S8", SignalKind.THROTTLE,
                         datetime(2021, 1, 1, tzinfo=UTC) + timedelta(days=k), "t", strength=0.5,
                         expires_at=datetime(2021, 1, 1, tzinfo=UTC) + timedelta(days=k, hours=36))
            for k in range(60, 120)]
    r = run_backtest(prices, sigs, _cfg(use_s8=True), date(2021, 1, 1)).daily.set_index("day")
    assert r.loc[date(2021, 2, 20), "gross"] == pytest.approx(1.0, abs=0.02)
    assert r.loc[date(2021, 4, 1), "gross"] == pytest.approx(0.5, abs=0.03)
    assert r.loc[date(2021, 6, 1), "gross"] == pytest.approx(1.0, abs=0.05)


def test_load_prices_from_store(store):
    df = pd.DataFrame({
        "venue": "binance", "market": "spot", "symbol": ["BTCUSDT", "ARBUSDT"],
        "open_time": [ts("2024-01-01"), ts("2024-01-01")],
        "close_time": [ts("2024-01-01 23:59:59.999")] * 2, "open": [1.0, 2.0],
        "close": [1.5, 2.5], "quote_volume": [10.0, 20.0], "source": "api"})
    tables.upsert(store, "cx_klines_daily", df)
    p = load_prices(store)
    assert set(p["asset"]) == {"BTC", "ARB"}
    assert p["day"].iloc[0] == date(2024, 1, 1)


def test_backtest_deterministic_across_hash_seeds():
    """Set iteration order must not leak into trades (it did once: 1,170 vs 1,168 trades)."""
    import os
    import subprocess
    import sys

    root = str(__import__("pathlib").Path(__file__).parents[2])
    code = (
        "import sys; sys.path.insert(0, ROOT)\n"
        "from datetime import date\n"
        "import numpy as np\n"
        "from tests.crypto.test_features_backtest import _prices, _cfg, ALTS\n"
        "from alphaprint.crypto.backtest import run_backtest\n"
        "rng = np.random.default_rng(7)\n"
        "assets = ('BTC', 'ETH') + ALTS\n"
        "paths = dict((a, 100 * np.exp(np.cumsum(rng.normal(0, 0.05, 200)))) for a in assets)\n"
        "r = run_backtest(_prices(paths=paths), [], _cfg(), date(2021, 1, 1))\n"
        "print(r.summary['n_trades'], repr(r.summary['final_equity']))\n"
    ).replace("ROOT", repr(root))
    outs = set()
    for seed in ("1", "2"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             env=env, check=True)
        outs.add(res.stdout.strip())
    assert len(outs) == 1


def test_build_features_drops_unclosed_day(store):
    from alphaprint.crypto.features import build_features

    rows = []
    for d in ("2024-01-01", "2024-01-02"):
        rows.append({"venue": "binance", "symbol": "BTCUSDT", "funding_time": ts(d + " 08:00"),
                     "interval_hours": 8.0, "rate": 0.0001})
    tables.upsert(store, "cx_funding", pd.DataFrame(rows))
    f = build_features(store, now=datetime(2024, 1, 2, 12, tzinfo=UTC))
    assert f["day"].tolist() == [date(2024, 1, 1)]  # 2024-01-02 closes at midnight
    assert len(build_features(store, now=datetime(2024, 1, 3, tzinfo=UTC))) == 2


def test_throttle_off_by_default():
    prices = _prices()
    sigs = [SignalOutput("S8", SignalKind.THROTTLE,
                         datetime(2021, 1, 1, tzinfo=UTC) + timedelta(days=k), "t", strength=0.5,
                         expires_at=datetime(2021, 1, 1, tzinfo=UTC) + timedelta(days=k, hours=36))
            for k in range(60, 120)]
    r = run_backtest(prices, sigs, _cfg(), date(2021, 1, 1)).daily.set_index("day")
    assert r.loc[date(2021, 4, 1), "gross"] == pytest.approx(1.0, abs=0.02)
