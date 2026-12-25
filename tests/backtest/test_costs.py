import pytest

from alphaprint.backtest.costs import IndianDeliveryCosts, LiquiditySlippage, NoSlippage
from alphaprint.core.models import CostModel


def test_round_trip_one_lakh_about_024_pct():
    c = IndianDeliveryCosts()
    # Buy: STT 100 + txn 3.07 + stamp 15 + SEBI 0.10 + GST 0.5706 = 118.7406
    # Sell: STT 100 + txn 3.07 + SEBI 0.10 + GST 0.5706 + DP 15.34 = 119.0806
    assert c.fill_cost("buy", 100_000, 1.0) == pytest.approx(118.7406)
    assert c.fill_cost("sell", 100_000, 1.0) == pytest.approx(119.0806)
    assert c.round_trip_pct(100_000) == pytest.approx(0.2378212)
    assert round(c.round_trip_pct(100_000), 2) == 0.24


def test_round_trip_ten_thousand_about_038_pct():
    c = IndianDeliveryCosts()
    assert c.round_trip_pct(10_000) == pytest.approx(0.3758812)
    assert round(c.round_trip_pct(10_000), 2) == 0.38


def test_breakdown_sides():
    c = IndianDeliveryCosts()
    buy = c.breakdown("buy", 1000, 100.0)  # Rs 1 lakh
    sell = c.breakdown("sell", 1000, 100.0)
    assert buy["stt"] == pytest.approx(100.0) and sell["stt"] == pytest.approx(100.0)
    assert buy["stamp_duty"] == pytest.approx(15.0) and sell["stamp_duty"] == 0.0
    assert buy["dp_charge"] == 0.0 and sell["dp_charge"] == pytest.approx(15.34)
    assert buy["sebi_fee"] == pytest.approx(0.10)
    assert buy["gst"] == pytest.approx(0.18 * (3.07 + 0.10))
    # The DP charge is per scrip per sell day: a second sell the same day pays none.
    assert c.fill_cost("sell", 1000, 100.0, first_sell_of_day=False) == pytest.approx(
        sell["total"] - 15.34)


def test_every_charge_is_a_parameter():
    zero = IndianDeliveryCosts(stt_rate=0, txn_charge_rate=0, stamp_duty_rate=0,
                               sebi_fee_per_crore=0, dp_charge_per_sell=0)
    assert zero.fill_cost("sell", 1000, 100.0) == 0.0
    broker = IndianDeliveryCosts(stt_rate=0, txn_charge_rate=0, stamp_duty_rate=0,
                                 sebi_fee_per_crore=0, dp_charge_per_sell=0,
                                 brokerage_rate=0.001, brokerage_cap=20.0)
    # 0.1% of Rs 1 lakh = 100, capped at 20, plus 18% GST.
    assert broker.fill_cost("buy", 1000, 100.0) == pytest.approx(20 * 1.18)
    model: CostModel = IndianDeliveryCosts()  # satisfies the core protocol
    assert model.fill_cost("buy", 10, 100.0, None) > 0


def test_bad_side_rejected():
    with pytest.raises(ValueError):
        IndianDeliveryCosts().fill_cost("short", 1, 1.0)


def test_slippage_buckets_from_median_turnover():
    s = LiquiditySlippage(impact_bps=0.0)
    crore = 1e7
    assert s.slippage_bps(500 * crore) == 5.0
    assert s.slippage_bps(50 * crore) == 10.0
    assert s.slippage_bps(10 * crore) == 20.0
    assert s.slippage_bps(2 * crore) == 40.0
    assert s.slippage_bps(0.5 * crore) == 75.0
    assert s.slippage_bps(0.1 * crore) == 150.0
    assert s.slippage_bps(None) == 150.0  # unknown liquidity: worst bucket


def test_slippage_impact_and_direction():
    s = LiquiditySlippage()
    crore = 1e7
    # Rs 10 cr a day, order Rs 10 lakh = 1% participation: 20 + 100 * sqrt(0.01) = 30 bps.
    assert s.slippage_bps(10 * crore, 0.01 * 10 * crore) == pytest.approx(30.0)
    assert s.fill_price("buy", 100.0, 10 * crore, 0.01 * 10 * crore) == pytest.approx(100.30)
    assert s.fill_price("sell", 100.0, 10 * crore, 0.01 * 10 * crore) == pytest.approx(99.70)
    assert NoSlippage().fill_price("buy", 100.0, None) == 100.0
