from datetime import date, timedelta

import pandas as pd
import pytest

from alphaprint.backtest.costs import IndianDeliveryCosts
from alphaprint.backtest.data import Calendar
from alphaprint.backtest.engine import run_backtest
from alphaprint.backtest.tax import IndianEquityTax
from alphaprint.core.timeutil import ist

from .conftest import DAYS, add_stock, close_px, config, isin_for, open_px, sig, weekdays
from .conftest import HOLIDAY as HOLIDAY_FOR_TEST

START, END = date(2026, 2, 2), date(2026, 3, 27)


def fills(res, side=None):
    f = res.fills
    return f if side is None else f[f["side"] == side].reset_index(drop=True)


def test_calendar_fill_dates_match_store_next_open(market):
    cal = Calendar.from_store(market, date(2026, 1, 1), date(2026, 6, 30))
    stamps = [ist(2026, 2, 16, 21, 0), ist(2026, 2, 17, 8, 0), ist(2026, 2, 18, 9, 14),
              ist(2026, 2, 18, 9, 15), ist(2026, 2, 20, 16, 0), ist(2026, 2, 21, 10, 0),
              ist(2026, 4, 30, 18, 0), ist(2026, 5, 4, 7, 0)]
    for ts in stamps:
        assert cal.fill_date(ts) == market.next_open(ts).date(), ts
    # A UTC timestamp is converted to IST first: 03:30 UTC = 09:00 IST, before the open.
    assert cal.fill_date(pd.Timestamp("2026-02-19 03:30", tz="UTC")) == date(2026, 2, 19)


def test_fill_timing_next_open_after_public_time(market):
    signals = [
        # Monday evening; Tuesday is a holiday -> Wednesday's open.
        sig("S1", "long_entry", ist(2026, 2, 16, 21, 0), "AAA", hold_days=5),
        # Pre-open on a trading day -> that day's open.
        sig("S1", "long_entry", ist(2026, 2, 20, 8, 0), "BBB", hold_days=5),
        # Exactly 09:15 is too late for that open.
        sig("S1", "long_entry", ist(2026, 2, 20, 9, 15), "CCC", hold_days=5),
    ]
    res = run_backtest(market, START, END, signals=signals, config=config())
    buys = fills(res, "buy").set_index("symbol")
    assert buys.loc["AAA", "date"] == date(2026, 2, 18)
    assert buys.loc["BBB", "date"] == date(2026, 2, 20)
    assert buys.loc["CCC", "date"] == date(2026, 2, 23)
    for sym in ("AAA", "BBB", "CCC"):
        d = buys.loc[sym, "date"]
        assert buys.loc[sym, "price"] == pytest.approx(open_px(market, sym, d))


def test_equal_weight_sizing_and_costs(market):
    res = run_backtest(market, START, END, config=config(),
                       signals=[sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA",
                                    hold_days=5)])
    buy = fills(res, "buy").iloc[0]
    px = open_px(market, "AAA", date(2026, 2, 18))
    qty = int(250_000 // px)  # 1/4 of Rs 10 lakh
    assert buy["quantity"] == qty
    assert buy["costs"] == pytest.approx(IndianDeliveryCosts().fill_cost("buy", qty, px))
    sell = fills(res, "sell").iloc[0]
    assert sell["costs"] == pytest.approx(
        IndianDeliveryCosts().fill_cost("sell", qty, sell["price"]))
    # Cash accounting: final equity = capital + trade P&L - tax.
    t = res.trades.iloc[0]
    expected_pnl = qty * sell["price"] - sell["costs"] - (qty * px + buy["costs"])
    assert t["pnl"] == pytest.approx(expected_pnl)
    final = res.equity["equity"].iloc[-1]
    assert final == pytest.approx(1_000_000 + expected_pnl - res.equity["cum_tax"].iloc[-1])


def test_hold_days_exit_at_open(market):
    res = run_backtest(market, START, END, config=config(),
                       signals=[sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA",
                                    hold_days=5)])
    t = res.trades.iloc[0]
    # Entry 18 Feb; five trading days later is 25 Feb (19, 20, 23, 24, 25).
    assert t["entry_date"] == date(2026, 2, 18)
    assert t["exit_date"] == date(2026, 2, 25)
    assert t["holding_days"] == 5
    assert t["exit_reason"] == "hold_days"
    assert t["exit_price"] == pytest.approx(open_px(market, "AAA", date(2026, 2, 25)))


def test_default_hold_days_when_signal_has_none(market):
    res = run_backtest(market, START, END, config=config(default_hold_days=3),
                       signals=[sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA")])
    assert res.trades.iloc[0]["exit_date"] == date(2026, 2, 23)


def test_exit_signal_at_next_open(market):
    res = run_backtest(market, START, END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA", hold_days=30),
        sig("S9", "exit", ist(2026, 2, 19, 18), "AAA")])
    t = res.trades.iloc[0]
    assert t["exit_date"] == date(2026, 2, 20)
    assert t["exit_reason"] == "exit_signal:S9"


def test_veto_forces_exit_and_blocks_entries(market):
    res = run_backtest(market, START, END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA", hold_days=30),
        sig("S3", "veto", ist(2026, 2, 23, 18), "AAA", expires_at=ist(2026, 3, 9, 15, 30)),
        sig("S1", "long_entry", ist(2026, 2, 24, 20), "AAA", hold_days=5),  # vetoed
        sig("S1", "long_entry", ist(2026, 3, 9, 20), "AAA", hold_days=5),   # after expiry
    ])
    first = res.trades.iloc[0]
    assert first["exit_date"] == date(2026, 2, 24)
    assert first["exit_reason"] == "veto"
    assert first["exit_price"] == pytest.approx(open_px(market, "AAA", date(2026, 2, 24)))
    skipped = res.skipped.set_index("as_of")
    assert skipped["reason"].tolist() == ["vetoed"]
    buys = fills(res, "buy")
    assert buys["date"].tolist() == [date(2026, 2, 18), date(2026, 3, 10)]


def test_veto_without_expiry_uses_default_days(market):
    res = run_backtest(market, START, END, config=config(default_veto_days=3), signals=[
        sig("S3", "veto", ist(2026, 2, 18, 18), "AAA"),           # active 19, 20, 23
        sig("S1", "long_entry", ist(2026, 2, 19, 20), "AAA", hold_days=2),   # 20th: vetoed
        sig("S1", "long_entry", ist(2026, 2, 23, 20), "AAA", hold_days=2),   # 24th: allowed
    ])
    assert res.skipped["reason"].tolist() == ["vetoed"]
    assert fills(res, "buy")["date"].tolist() == [date(2026, 2, 24)]


def test_max_positions_ranks_by_strength(market):
    signals = [sig("S1", "long_entry", ist(2026, 2, 16, 21), s, hold_days=5, strength=w)
               for s, w in (("AAA", 0.2), ("BBB", 0.9), ("CCC", 0.5))]
    res = run_backtest(market, START, END, signals=signals,
                       config=config(max_positions=2, max_weight=0.5))
    assert sorted(fills(res, "buy")["symbol"]) == ["BBB", "CCC"]
    assert res.skipped["reason"].tolist() == ["max_positions"]


def test_max_weight_and_adv_caps(store):
    add_stock(store, "BIG", base=100.0, volume=1_000_000)  # ~Rs 10 cr a day
    add_stock(store, "THIN", base=100.0, volume=10_000)    # ~Rs 10 lakh a day
    signals = [sig("S1", "long_entry", ist(2026, 2, 16, 21), s, hold_days=5)
               for s in ("BIG", "THIN")]
    res = run_backtest(store, START, END, signals=signals,
                       config=config(max_positions=2, max_weight=0.10, adv_cap=0.02))
    buys = fills(res, "buy").set_index("symbol")
    assert buys.loc["BIG", "value"] <= 100_000 + 1e-6  # 10% of Rs 10 lakh, not the 50% slot
    assert buys.loc["BIG", "value"] > 99_000
    assert buys.loc["THIN", "value"] <= 0.02 * 10_000 * 106 + 1e-6  # 2% of ~Rs 10 lakh
    assert buys.loc["THIN", "value"] > 15_000


def test_no_entry_without_liquidity_history(store):
    add_stock(store, "NEW", days=weekdays(date(2026, 2, 12), date(2026, 4, 30)))
    res = run_backtest(store, START, END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "NEW", hold_days=5)])
    assert res.fills.empty
    assert res.skipped["reason"].tolist() == ["no_liquidity_history"]


def test_throttle_scales_new_entries_and_trims(market):
    res = run_backtest(market, START, END, config=config(), signals=[
        sig("S8", "throttle", ist(2026, 2, 13, 18), strength=0.5,
            expires_at=ist(2026, 3, 31, 15, 30)),
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA", hold_days=20),
    ])
    buy = fills(res, "buy").iloc[0]
    assert buy["value"] == pytest.approx(125_000, rel=0.01)  # half of the 25% slot

    res2 = run_backtest(market, START, END, config=config(), signals=[
        *[sig("S1", "long_entry", ist(2026, 2, 16, 21), s, hold_days=20)
          for s in ("AAA", "BBB", "CCC", "DDD")],
        sig("S8", "throttle", ist(2026, 2, 20, 18), strength=0.5,
            expires_at=ist(2026, 3, 31, 15, 30)),
    ])
    trims = res2.fills[res2.fills["reason"] == "throttle"]
    assert set(trims["date"]) == {date(2026, 2, 23)}
    eq = res2.equity.loc[date(2026, 2, 23)]
    assert eq["gross"] / eq["equity"] == pytest.approx(0.5, abs=0.02)


def _split_prices(pre=500.0, post=100.0, ex=date(2026, 3, 2)):
    def fn(i, d):
        o = (pre if d < ex else post) * (1.001 ** i)
        return o, o * 1.002
    return fn


def test_split_adjusts_share_count(store):
    isin = add_stock(store, "SPL", price_fn=_split_prices(), volume=400_000)
    store.upsert_corporate_actions(pd.DataFrame([{
        "isin": isin, "symbol": "SPL", "ex_date": date(2026, 3, 2), "action_type": "split",
        "adj_factor": 0.2}]))
    res = run_backtest(store, START, END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "SPL", hold_days=15)])
    buy, sell = fills(res, "buy").iloc[0], fills(res, "sell").iloc[0]
    assert sell["date"] > date(2026, 3, 2)
    assert sell["quantity"] == pytest.approx(5 * buy["quantity"])
    # No fake 80% loss across the ex-date.
    eq = res.equity["equity"]
    assert eq.loc[date(2026, 3, 2)] / eq.loc[date(2026, 2, 27)] == pytest.approx(1.0, abs=0.01)
    assert res.trades.iloc[0]["return"] > 0
    assert "suspicious_move" not in set(res.flags["flag"])
    assert "corporate_action" in set(res.flags["flag"])


def test_missing_split_record_is_flagged(store):
    add_stock(store, "SPL", price_fn=_split_prices(), volume=400_000)
    res = run_backtest(store, START, END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "SPL", hold_days=15)])
    flags = res.flags[res.flags["flag"] == "suspicious_move"]
    assert flags["date"].tolist() == [date(2026, 3, 2)]


def test_bonus_doubles_share_count(store):
    isin = add_stock(store, "BON", price_fn=_split_prices(pre=200.0, post=100.0))
    store.upsert_corporate_actions(pd.DataFrame([{
        "isin": isin, "symbol": "BON", "ex_date": date(2026, 3, 2), "action_type": "bonus",
        "adj_factor": 0.5}]))
    res = run_backtest(store, START, END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "BON", hold_days=15)])
    buy, sell = fills(res, "buy").iloc[0], fills(res, "sell").iloc[0]
    assert sell["quantity"] == pytest.approx(2 * buy["quantity"])


def test_dividend_credited_net_of_tax(store):
    isin = add_stock(store, "DIV", drift=0.0, gap=0.0)
    store.upsert_corporate_actions(pd.DataFrame([{
        "isin": isin, "symbol": "DIV", "ex_date": date(2026, 2, 24), "action_type": "dividend",
        "amount": 5.0}]))
    res = run_backtest(store, START, END, config=config(dividend_tax_rate=0.3), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "DIV", hold_days=10)])
    qty = fills(res, "buy").iloc[0]["quantity"]
    assert res.equity["cum_dividends"].iloc[-1] == pytest.approx(qty * 5.0 * 0.7)
    assert res.trades.iloc[0]["dividends"] == pytest.approx(qty * 5.0 * 0.7)


def test_delisted_stock_marked_at_last_price_and_flagged(store):
    add_stock(store, "AAA")
    last_bar = date(2026, 3, 10)
    add_stock(store, "DEL", days=[d for d in DAYS if d <= last_bar])
    res = run_backtest(store, START, END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "DEL", hold_days=40)])
    last_close = close_px(store, "DEL", last_bar)
    qty = fills(res, "buy").iloc[0]["quantity"]
    eq = res.equity
    later = eq.loc[date(2026, 3, 20)]
    assert later["stale"] == 1
    assert later["gross"] == pytest.approx(qty * last_close)
    flags = set(res.flags["flag"])
    assert {"stale_price", "no_price_at_end"} <= flags
    t = res.trades.iloc[0]
    assert t["exit_reason"] == "end_of_test_stale"
    assert t["exit_price"] == pytest.approx(last_close)
    assert bool(t["stale_exit"])


def test_exit_waits_for_a_bar_when_suspended(store):
    gap = {date(2026, 3, 2) + timedelta(days=k) for k in range(5)}  # 2-6 March
    add_stock(store, "AAA")
    add_stock(store, "SUS", days=[d for d in DAYS if d not in gap])
    res = run_backtest(store, START, END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "SUS", hold_days=8)])
    t = res.trades.iloc[0]
    assert t["exit_date"] == date(2026, 3, 9)  # due 2 March, first bar after the gap
    assert t["exit_reason"] == "hold_days"
    assert "exit_deferred_no_price" in set(res.flags["flag"])


def test_tax_paid_at_financial_year_end(market):
    res = run_backtest(market, date(2026, 2, 2), date(2026, 4, 30),
                       config=config(tax_model=IndianEquityTax()), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "DDD", hold_days=10),
        sig("S1", "long_entry", ist(2026, 4, 1, 21), "DDD", hold_days=5)])
    t0, t1 = res.trades.iloc[0], res.trades.iloc[1]
    assert t0["taxable_gain"] > 0
    # STT is not deductible: the taxable gain is larger than the cash P&L.
    assert t0["taxable_gain"] > t0["pnl"]
    eq = res.equity
    assert eq.loc[date(2026, 3, 30), "cum_tax"] == 0.0
    assert eq.loc[date(2026, 3, 31), "cum_tax"] == pytest.approx(0.208 * t0["taxable_gain"])
    taxes = res.taxes.set_index("fy")
    assert list(taxes.index) == ["FY2025-26", "FY2026-27"]
    assert taxes.loc["FY2026-27", "tax"] == pytest.approx(0.208 * max(t1["taxable_gain"], 0))
    assert eq["cum_tax"].iloc[-1] == pytest.approx(taxes["tax"].sum())


def test_signals_read_from_store(market):
    market.write_signals([sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA", hold_days=5)],
                         run_id="r1")
    market.write_signals([sig("S1", "long_entry", ist(2026, 2, 16, 21), "BBB", hold_days=5)],
                         run_id="r2")
    res = run_backtest(market, START, END, run_id="r1", config=config())
    assert fills(res, "buy")["symbol"].tolist() == ["AAA"]
    assert res.trades.iloc[0]["isin"] == isin_for("AAA")


def test_default_slippage_moves_fills_against_us(market):
    from alphaprint.backtest.costs import LiquiditySlippage

    res = run_backtest(market, START, END, config=config(slippage=LiquiditySlippage()),
                       signals=[sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA",
                                    hold_days=5)])
    buy, sell = fills(res, "buy").iloc[0], fills(res, "sell").iloc[0]
    assert buy["price"] > buy["ref_price"] and sell["price"] < sell["ref_price"]
    assert res.equity["cum_slippage"].iloc[-1] > 0


def test_signals_before_start_are_not_traded(market):
    res = run_backtest(market, date(2026, 3, 2), END, config=config(), signals=[
        sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA", hold_days=5),
        sig("S1", "long_entry", ist(2026, 3, 2, 21), "BBB", hold_days=5)])
    assert fills(res, "buy")["symbol"].tolist() == ["BBB"]


def test_veto_from_before_start_still_applies(market):
    res = run_backtest(market, date(2026, 3, 2), END, config=config(), signals=[
        sig("S3", "veto", ist(2026, 2, 26, 19), "AAA", expires_at=ist(2026, 3, 20, 15, 30)),
        sig("S1", "long_entry", ist(2026, 3, 2, 21), "AAA", hold_days=5)])
    assert res.fills.empty and res.skipped["reason"].tolist() == ["vetoed"]


def test_dividend_with_ex_date_on_holiday_is_credited(store):
    isin = add_stock(store, "DIV", drift=0.0, gap=0.0)
    store.upsert_corporate_actions(pd.DataFrame([{
        "isin": isin, "symbol": "DIV", "ex_date": HOLIDAY_FOR_TEST, "action_type": "dividend",
        "amount": 2.0}]))
    res = run_backtest(store, START, END, config=config(dividend_tax_rate=0.0), signals=[
        sig("S1", "long_entry", ist(2026, 2, 12, 21), "DIV", hold_days=10)])
    qty = fills(res, "buy").iloc[0]["quantity"]
    assert res.equity["cum_dividends"].iloc[-1] == pytest.approx(qty * 2.0)
