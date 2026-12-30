"""Intraday account: fees, fills (no peeking, stop first), account limits and the four rules."""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
import pytest

from alphaprint.intraday import binance_1m, config, yahoo
from alphaprint.intraday.costs import CryptoCosts, IndiaIntradayCosts, Slippage
from alphaprint.intraday.engine import (
    Account,
    Candidate,
    DayBars,
    Setup,
    iter_days,
    run_account,
    simulate,
)
from alphaprint.intraday.rules import (
    GapFade,
    IntradayMomentum,
    OpeningRangeBreakout,
    VwapPullback,
    vwap,
)
from alphaprint.intraday.universe import next_session_day

NO_SLIP = Slippage(0.0, 0.0)


def make_day(prices, market="india", start=(9, 15), bar_min=1, symbol="X", vol=1000.0,
             prev_close=None, skip=frozenset(), day=date(2026, 12, 1)):
    """prices: list of (open, high, low, close) bars from `start`."""
    session = config.SESSIONS[market]
    m0 = start[0] * 60 + start[1]
    n = len(prices)
    mod = np.array([m0 + i * bar_min for i in range(n)])
    base = pd.Timestamp(day, tz=session.tz) + pd.Timedelta(minutes=m0)
    ts = (base + pd.to_timedelta(np.arange(n) * bar_min, unit="m")).tz_convert("UTC")
    arr = np.array(prices, dtype=float)
    vols = np.full(n, vol) if np.isscalar(vol) else np.array(vol, dtype=float)
    return DayBars(symbol, day, session, bar_min, ts.tz_localize(None).to_numpy(), mod, arr[:, 0], arr[:, 1],
                   arr[:, 2], arr[:, 3], vols, prev_close, frozenset(skip))


def flat(p, n):
    return [(p, p, p, p)] * n


# ---------------------------------------------------------------------------------- costs
def test_india_round_trip_25k_matches_rules_doc():
    c = IndiaIntradayCosts()
    total = c.round_trip(1, 25_000, 25_000)
    assert total == pytest.approx(26.5, abs=0.3)


def test_india_brokerage_capped_at_20():
    c = IndiaIntradayCosts()
    big = c.order("buy", 1_000_000)
    assert big < 1_000_000 * 0.0003  # 300 uncapped
    assert c.order("sell", 100_000) > c.order("buy", 100_000)  # STT on the sell side


def test_india_short_charges_stt_on_entry():
    c = IndiaIntradayCosts()
    assert c.round_trip(-1, 30_000, 20_000) > c.round_trip(1, 30_000, 20_000)


def test_crypto_costs_and_funding():
    c = CryptoCosts()
    assert c.round_trip(1, 10_000, 10_000) == pytest.approx(20.0)
    assert c.round_trip(1, 10_000, 10_000, crosses_funding=True) == pytest.approx(21.0)


# ---------------------------------------------------------------------------------- fills
def test_entry_is_next_bar_open_not_decision_close():
    day = make_day([(100, 101, 99, 100.5), (102, 103, 101.5, 102.5)] + flat(102.5, 10))
    c = simulate(day, Setup("T", 1, 0, stop=95.0), NO_SLIP)
    assert c.entry_price == 102.0
    assert c.entry_ts == pd.Timestamp(day.ts[1], tz="UTC")


def test_stop_wins_when_bar_hits_both():
    day = make_day([(100, 100, 100, 100), (100, 100, 100, 100), (100, 110, 90, 100)]
                   + flat(100, 5))
    c = simulate(day, Setup("T", 1, 0, stop=95.0, target=105.0), NO_SLIP)
    assert c.reason == "stop" and c.exit_price == 95.0


def test_stop_gap_fills_at_worse_open():
    day = make_day([(100, 100, 100, 100), (100, 100, 100, 100), (90, 91, 89, 90)]
                   + flat(90, 5))
    c = simulate(day, Setup("T", 1, 0, stop=95.0), NO_SLIP)
    assert c.reason == "stop" and c.exit_price == 90.0


def test_short_target_and_slippage_direction():
    slip = Slippage(10.0, 20.0)
    day = make_day([(100, 100, 100, 100), (100, 100, 100, 100), (99, 99, 94, 95)]
                   + flat(95, 5))
    c = simulate(day, Setup("T", -1, 0, stop=103.0, target=96.0), slip)
    assert c.entry_price == pytest.approx(100 * 0.999)  # a short sells below the open
    assert c.reason == "target" and c.exit_price == pytest.approx(96 * 1.001)


def test_time_exit_at_flat_bar_open():
    prices = flat(100, 360) + [(101, 101, 101, 101)] * 15
    day = make_day(prices)  # 9:15 .. 15:30
    c = simulate(day, Setup("T", 1, 0, stop=90.0), NO_SLIP)
    assert c.reason == "time"
    assert pd.Timestamp(c.exit_ts).tz_convert(config.INDIA.tz).strftime("%H:%M") == "15:15"
    assert c.exit_price == 101.0


def test_gapped_through_stop_is_cancelled():
    day = make_day([(100, 100, 100, 100), (94, 95, 93, 94)] + flat(94, 5))
    assert simulate(day, Setup("T", 1, 0, stop=95.0), NO_SLIP) is None


def test_crypto_funding_flag():
    day = make_day(flat(100, 300), market="crypto", start=(14, 30))
    c = simulate(day, Setup("T", 1, 0, stop=90.0), NO_SLIP)
    assert c.crosses_funding


# ------------------------------------------------------------------------------- account
def _cand(i, day=date(2026, 12, 1), pnl_sign=1, rule="T", symbol=None, minutes=(0, 30)):
    t0 = pd.Timestamp("2026-12-01 04:00", tz="UTC") + pd.Timedelta(minutes=minutes[0] + i)
    return Candidate(rule, symbol or f"S{i}", "india", day, 1, t0,
                     t0 + pd.Timedelta(minutes=minutes[1]), 100.0, 100.0 + pnl_sign * 2.0,
                     1.0, "x")


def test_risk_sizing_and_position_cap():
    res = run_account([_cand(0)], lambda m: IndiaIntradayCosts())
    t = res.trades[0]
    # 0.5% of 1 lakh = 500 at Rs 1 risk -> 500 shares = Rs 50,000, capped at Rs 25,000
    assert t.qty == 250


def test_max_four_open_positions():
    res = run_account([_cand(i) for i in range(6)], lambda m: IndiaIntradayCosts())
    assert len(res.trades) == 4 and res.skipped["max_open"] == 2


def test_daily_loss_limit_stops_new_trades():
    losers = [Candidate("T", f"L{i}", "india", date(2026, 12, 1), 1,
                        pd.Timestamp("2026-12-01 04:00", tz="UTC") + pd.Timedelta(minutes=2 * i),
                        pd.Timestamp("2026-12-01 04:01", tz="UTC") + pd.Timedelta(minutes=2 * i),
                        100.0, 97.0, 1.0, "stop") for i in range(5)]
    res = run_account(losers, lambda m: IndiaIntradayCosts())
    # each loses about Rs 750 + fees: two reach the limit, the rest are skipped
    assert len(res.trades) == 2 and res.skipped["loss_limit"] == 3


def test_equity_compounds_across_days():
    c1, c2 = _cand(0), _cand(0, day=date(2026, 12, 2))
    res = run_account([c1, c2], lambda m: IndiaIntradayCosts())
    assert res.equity.iloc[-1] == pytest.approx(config.START_CASH + sum(t.pnl for t in
                                                                        res.trades))


def test_per_day_cap():
    cs = [_cand(0, symbol="A", minutes=(0, 1)), _cand(5, symbol="A", minutes=(0, 1)),
          _cand(9, symbol="A", minutes=(0, 1))]
    res = run_account(cs, lambda m: IndiaIntradayCosts(), per_day_cap={"T": 2})
    assert len(res.trades) == 2 and res.skipped["day_cap"] == 1


def test_account_param_override():
    res = run_account([_cand(0)], lambda m: IndiaIntradayCosts(),
                      acct=Account(max_position=10_000))
    assert res.trades[0].qty == 100


# --------------------------------------------------------------------------------- rules
def _orb_state(n=5, vol=15_000.0):  # per-day sums of the 15 range bars
    return {"first_vol": [vol] * n}


def test_orb_long_breakout():
    rng = [(100, 100.5, 99.8, 100.2)] * 15
    after = [(100.2, 100.6, 100.1, 100.4)] * 3 + [(100.4, 101, 100.3, 100.9)] + flat(100.9, 20)
    day = make_day(rng + after, vol=[2000] * 15 + [1000] * 24)
    s = OpeningRangeBreakout().setups(day, _orb_state())
    assert len(s) == 1 and s[0].side == 1 and s[0].decide_idx == 18
    assert s[0].stop == 99.8 and s[0].target_r == 2.0


def test_orb_needs_relative_volume_and_history():
    rng = [(100, 100.5, 99.8, 100.2)] * 15
    after = [(100.4, 101, 100.3, 100.9)] + flat(100.9, 20)
    day = make_day(rng + after)
    assert OpeningRangeBreakout().setups(day, _orb_state()) == []  # volume only 1x
    st: dict = {}
    assert OpeningRangeBreakout().setups(day, st) == [] and st["first_vol"]  # no history yet


def test_orb_wide_range_uses_midpoint_stop():
    rng = [(100, 101.5, 99.9, 100)] * 15  # width 1.6%
    after = [(101, 102, 101, 101.8)] + flat(101.8, 20)
    day = make_day(rng + after, vol=[2000] * 15 + [1000] * 21)
    s = OpeningRangeBreakout().setups(day, _orb_state())
    assert s[0].stop == pytest.approx((101.5 + 99.9) / 2)


def test_momentum_india_uses_prev_close_and_times():
    prices = [(101, 101, 101, 101)] * 375  # flat at +1% vs prev close 100
    day = make_day(prices, prev_close=100.0)
    s = IntradayMomentum().setups(day, {})
    assert len(s) == 1 and s[0].side == 1
    assert day.mod[s[0].decide_idx] + 1 == 14 * 60 + 45


def test_momentum_crypto_threshold():
    prices = [(100, 100, 100, 100)] + [(100.2, 100.2, 100.2, 100.2)] * 389
    btc = make_day(prices, market="crypto", start=(14, 30), symbol="BTC")
    sol = make_day(prices, market="crypto", start=(14, 30), symbol="SOL")
    assert IntradayMomentum().setups(btc, {}) == []  # 0.2% < 0.25%
    prices2 = [(100, 100, 100, 100)] + [(100.3, 100.3, 100.3, 100.3)] * 389
    assert len(IntradayMomentum().setups(make_day(prices2, market="crypto", start=(14, 30),
                                                  symbol="BTC"), {})) == 1
    assert IntradayMomentum().setups(make_day(prices2, market="crypto", start=(14, 30),
                                              symbol="SOL"), {}) == []  # needs 0.5%
    assert sol is not None


def test_vwap_running_average():
    day = make_day([(10, 10, 10, 10), (20, 20, 20, 20)], vol=[1, 3])
    assert vwap(day).tolist() == [10.0, 17.5]


def test_vwap_pullback_long():
    trend = [(101 + i * 0.01, 101.2 + i * 0.01, 101 + i * 0.01, 101.1 + i * 0.01)
             for i in range(60)]
    touch = [(101.5, 101.6, 100.5, 101.55)]  # dips to VWAP, closes above
    day = make_day(trend + touch + flat(101.6, 30), prev_close=100.0)
    s = VwapPullback().setups(day, {})
    assert s and s[0].side == 1 and s[0].decide_idx == 60
    assert s[0].stop <= 101.55 * (1 - 0.002)


def test_gap_fade_short_and_skip():
    first = [(102, 102.3, 101.8, 101.9)] * 15  # gap +2%, back below the open by 9:30
    day = make_day(first + flat(101.9, 20), prev_close=100.0)
    s = GapFade().setups(day, {})
    assert len(s) == 1 and s[0].side == -1
    assert s[0].target == pytest.approx(101.0) and s[0].stop == pytest.approx(102.3 * 1.001)
    skipped = make_day(first + flat(101.9, 20), prev_close=100.0, skip={"overnight_filing"})
    assert GapFade().setups(skipped, {}) == []
    big = make_day([(104, 104, 103, 103)] * 35, prev_close=100.0)
    assert GapFade().setups(big, {}) == []  # 4% gap: too big


def test_gap_fade_not_for_crypto():
    day = make_day(flat(100, 30), market="crypto", start=(14, 30), prev_close=98.0)
    assert GapFade().setups(day, {}) == []


# ---------------------------------------------------------------------------------- data
def test_iter_days_splits_by_session_and_drops_outside_hours():
    ts = pd.date_range("2026-12-01 03:40", periods=500, freq="1min", tz="UTC")  # 9:10 IST on
    bars = pd.DataFrame({"ts": ts, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0,
                         "volume": 1.0})
    days = list(iter_days(bars, "X", config.INDIA, 1))
    assert len(days) == 1 and days[0].mod[0] == 9 * 60 + 15 and days[0].mod[-1] == 15 * 60 + 29


def test_binance_csv_parses_ms_and_us_epochs():
    ms = b"1577836800000,7195.24,7196.25,7183.14,7186.68,51.6,1577836859999,0,0,0,0,0\n"
    us = b"1735689600000000,93576.0,93610.93,93537.5,93610.93,8.21,1735689659999999,0,0,0,0,0\n"
    a, b = binance_1m.parse_csv(ms), binance_1m.parse_csv(us)
    assert a["ts"][0] == pd.Timestamp("2020-01-01", tz="UTC")
    assert b["ts"][0] == pd.Timestamp("2025-01-01", tz="UTC")
    assert binance_1m.months(date(2020, 11, 5), date(2021, 2, 1)) == [(2020, 11), (2020, 12),
                                                                     (2021, 1)]


def test_yahoo_chart_parse_filters_hours_and_unclosed():
    t0 = int(pd.Timestamp("2026-12-01 09:14", tz=config.INDIA.tz).timestamp())
    stamps = [t0 + 60 * i for i in range(4)]
    body = {"chart": {"error": None, "result": [{"timestamp": stamps, "indicators": {"quote": [
        {"open": [1, 2, None, 4], "high": [1, 2, 3, 4], "low": [1, 2, 3, 4],
         "close": [1, 2, 3, 4], "volume": [0, None, 5, 6]}]}}]}}
    import json
    now = pd.Timestamp("2026-12-01 09:17:30", tz=config.INDIA.tz)
    df = yahoo.parse_chart(json.dumps(body).encode(), "1m", now=now)
    # 9:14 is pre-open, 9:16 has no open, 9:17 has not closed at 9:17:30
    assert df["open"].tolist() == [2.0] and df["volume"].tolist() == [0.0]
    assert yahoo.chart_url("M&M").endswith("M%26M.NS")


def test_next_session_day_for_overnight_filings():
    ist = config.INDIA.tz
    fri_evening = pd.Timestamp("2026-12-04 18:00", tz=ist)
    sat_noon = pd.Timestamp("2026-12-05 12:00", tz=ist)
    mon_early = pd.Timestamp("2026-12-07 08:00", tz=ist)
    mon_mid = pd.Timestamp("2026-12-07 11:00", tz=ist)
    assert next_session_day(fri_evening, 18 * 60) == date(2026, 12, 7)
    assert next_session_day(sat_noon, 12 * 60) == date(2026, 12, 7)
    assert next_session_day(mon_early, 8 * 60) == date(2026, 12, 7)
    assert next_session_day(mon_mid, 11 * 60) is None


def test_prev_close_lookup_reaches_iter_days():
    from alphaprint.intraday.backtest import _PrevClose

    pcs = _PrevClose([(date(2026, 11, 30), 100.0), (date(2026, 12, 1), 101.0)])
    ts = pd.date_range("2026-12-02 03:45", periods=30, freq="1min", tz="UTC")
    bars = pd.DataFrame({"ts": ts, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0,
                         "volume": 1.0})
    (day,) = list(iter_days(bars, "X", config.INDIA, 1, pcs))
    assert day.prev_close == 101.0


# ------------------------------------------------------------------------------- phase 2
def _crypto_day(prices, symbol="BTC", vol=None, oi=None, info=None):
    day = make_day(prices, market="crypto", start=(14, 30), symbol=symbol, vol=vol or 100.0)
    n = len(prices)
    day.extra = {"vol24": np.full(n, 100.0),
                 "oi_chg5": np.full(n, np.nan) if oi is None else np.array(oi, float)}
    day.info = info or {}
    return day


def _cascade(drop_to=97.5, n_after=80):
    from alphaprint.intraday.rules import LiquidationSnapBack  # noqa: F401
    bars = flat(100, 10)
    bars += [(100, 100, 99, 99), (99, 99, 98, 98), (98, 98, drop_to, drop_to)]  # -2.5%
    bars += [(drop_to, drop_to, drop_to - 0.2, drop_to - 0.1)]  # still falling
    bars += [(drop_to - 0.1, drop_to + 0.3, drop_to - 0.1, drop_to + 0.2)]  # first up close
    bars += flat(drop_to + 0.2, n_after)
    return bars


def test_snapback_triggers_on_loud_cascade():
    from alphaprint.intraday.rules import LiquidationSnapBack

    bars = _cascade()
    vol = [100.0] * len(bars)
    vol[12] = 600.0
    s = LiquidationSnapBack().setups(_crypto_day(bars, vol=vol), {})
    assert len(s) == 1 and s[0].side == 1 and s[0].decide_idx == 14
    low = 97.3
    assert s[0].stop == pytest.approx(low * 0.997)
    assert s[0].target == pytest.approx(low + 0.5 * (100 - low))
    assert s[0].max_hold_min == 60


def test_snapback_needs_volume_size_and_oi():
    from alphaprint.intraday.rules import LiquidationSnapBack

    bars = _cascade()
    quiet = [100.0] * len(bars)
    assert LiquidationSnapBack().setups(_crypto_day(bars, vol=quiet), {}) == []
    vol = [100.0] * len(bars)
    vol[12] = 600.0
    sol = _crypto_day(bars, symbol="SOL", vol=vol)  # 2.5% is below SOL's 3.5% bar
    assert LiquidationSnapBack().setups(sol, {}) == []
    oi_flat = [0.0] * len(bars)  # open interest known and unchanged: no forced selling
    assert LiquidationSnapBack().setups(_crypto_day(bars, vol=vol, oi=oi_flat), {}) == []
    oi_drop = [-0.05] * len(bars)
    assert len(LiquidationSnapBack().setups(_crypto_day(bars, vol=vol, oi=oi_drop), {})) == 1


def test_funding_drift_direction_and_times():
    from alphaprint.intraday.rules import FundingDrift

    day = _crypto_day(flat(100, 390), info={"fund_sig_pct": 0.97, "fund_1600_pct": 0.5})
    (s,) = FundingDrift().setups(day, {})
    assert s.side == -1 and day.mod[s.decide_idx] + 1 == 15 * 60 + 30
    assert s.exit_min == 16 * 60 + 5
    assert FundingDrift(peek=True).setups(day, {}) == []  # the final rate was ordinary
    low = _crypto_day(flat(100, 390), info={"fund_sig_pct": 0.02})
    assert FundingDrift().setups(low, {})[0].side == 1
    assert FundingDrift().setups(_crypto_day(flat(100, 390), info={"fund_sig_pct": 0.5}),
                                 {}) == []


def test_real_funding_paid_by_longs_received_by_shorts():
    day = _crypto_day(flat(100, 390), info={"fund_1600_rate": 0.001})
    long_c = simulate(day, Setup("T", 1, 59, stop=90.0, exit_min=16 * 60 + 5), NO_SLIP)
    short_c = simulate(day, Setup("T", -1, 59, stop=110.0, exit_min=16 * 60 + 5), NO_SLIP)
    assert long_c.crosses_funding and long_c.funding_rate == 0.001
    zero = CryptoCosts(0.0, 0.0)
    lr = run_account([long_c], lambda m: zero).trades[0]
    sr = run_account([short_c], lambda m: zero).trades[0]
    assert lr.pnl == pytest.approx(-0.001 * lr.qty * 100)
    assert sr.pnl == pytest.approx(0.001 * sr.qty * 100)


def test_funding_info_percentiles_use_past_only():
    import duckdb

    from alphaprint.intraday import futures
    from alphaprint.intraday.backtest import funding_info

    con = duckdb.connect(":memory:")
    con.execute(futures.SCHEMA)
    t = pd.date_range("2026-01-01", periods=3 * 120, freq="8h", tz="UTC")
    rates = np.full(len(t), 0.0001)
    i16 = len(t) - 1 - 3  # a 16:00 settlement near the end
    assert t[i16].hour == 16
    rates[i16] = 0.01  # an extreme rate
    df = pd.DataFrame({"symbol": "BTC", "funding_time": t, "interval_hours": 8.0,
                       "rate": rates})
    con.register("f", df)
    con.execute("INSERT INTO id_funding SELECT * FROM f")
    info = funding_info(con, "BTC")
    d = t[i16].date()
    assert info[d]["fund_1600_pct"] == 1.0  # above everything before it
    assert info[d]["fund_sig_pct"] == 0.0  # the 08:00 rate is ordinary (ties are not below)
    assert info[d]["fund_sig_rate"] == pytest.approx(0.0001)
