from datetime import date

import pytest

from alphaprint.backtest.tax import (
    HISTORICAL_REGIMES,
    IndianEquityTax,
    financial_year,
    fy_label,
    is_long_term,
)
from alphaprint.core.models import TaxModel

BARE = IndianEquityTax(cess_rate=0.0)


def trade(gain, buy, sell):
    return {"taxable_gain": gain, "buy_date": buy, "sell_date": sell}


def test_financial_year_boundaries():
    assert financial_year(date(2026, 3, 31)) == 2025
    assert financial_year(date(2026, 4, 1)) == 2026
    assert fy_label(2025) == "FY2025-26"


def test_long_term_needs_more_than_twelve_months():
    assert not is_long_term(date(2025, 1, 10), date(2026, 1, 10))
    assert is_long_term(date(2025, 1, 10), date(2026, 1, 11))


def test_stcg_twenty_percent_plus_cess():
    t = [trade(100_000, date(2025, 6, 1), date(2025, 9, 1))]
    assert BARE.tax_due(t) == pytest.approx(20_000)
    assert IndianEquityTax().tax_due(t) == pytest.approx(20_800)  # 4% cess
    model: TaxModel = IndianEquityTax()  # satisfies the core protocol
    assert model.tax_due(t) > 0


def test_ltcg_above_exemption():
    t = [trade(200_000, date(2024, 1, 1), date(2025, 6, 1))]
    assert BARE.tax_due(t) == pytest.approx((200_000 - 125_000) * 0.125)
    small = [trade(100_000, date(2024, 1, 1), date(2025, 6, 1))]
    assert BARE.tax_due(small) == 0.0


def test_short_term_loss_offsets_long_term_gain():
    t = [trade(-50_000, date(2025, 5, 1), date(2025, 7, 1)),
         trade(200_000, date(2024, 1, 1), date(2025, 6, 1))]
    assert BARE.tax_due(t) == pytest.approx((150_000 - 125_000) * 0.125)


def test_long_term_loss_does_not_offset_short_term_gain():
    t = [trade(100_000, date(2025, 5, 1), date(2025, 7, 1)),
         trade(-50_000, date(2024, 1, 1), date(2025, 6, 1))]
    res = BARE.compute_year(2025, t)
    assert res.tax == pytest.approx(20_000)
    assert res.lt_loss_carried == [(2025, 50_000)]


def test_short_term_loss_goes_against_short_term_gain_first():
    t = [trade(100_000, date(2025, 5, 1), date(2025, 7, 1)),
         trade(300_000, date(2024, 1, 1), date(2025, 6, 1)),
         trade(-60_000, date(2025, 5, 1), date(2025, 8, 1))]
    # ST 100k - 60k = 40k at 20%; LT 300k - 125k exemption = 175k at 12.5%.
    assert BARE.tax_due(t) == pytest.approx(40_000 * 0.20 + 175_000 * 0.125)


def test_tax_by_financial_year_with_carry_forward():
    t = [trade(-30_000, date(2025, 3, 1), date(2025, 3, 31)),   # FY2024-25 loss
         trade(100_000, date(2025, 3, 1), date(2025, 4, 1))]    # FY2025-26 gain
    years = BARE.by_financial_year(t)
    assert [y.label for y in years] == ["FY2024-25", "FY2025-26"]
    assert years[0].tax == 0.0 and years[0].st_loss_carried == [(2024, 30_000)]
    assert years[1].tax == pytest.approx(70_000 * 0.20)
    assert years[1].st_loss_carried == []


def test_carry_forward_expires_after_eight_years():
    res = BARE.compute_year(2026, [trade(100_000, date(2026, 5, 1), date(2026, 6, 1))],
                            st_carry=[(2017, 50_000), (2018, 10_000)])
    assert res.taxable_st == pytest.approx(90_000)  # 2017's loss is too old


def test_tax_due_takes_one_year_only():
    with pytest.raises(ValueError, match="one financial year"):
        BARE.tax_due([trade(1, date(2025, 3, 1), date(2025, 3, 31)),
                      trade(1, date(2025, 3, 1), date(2025, 4, 1))])


def test_historical_rates_change_on_23_july_2024():
    hist = IndianEquityTax(regimes=HISTORICAL_REGIMES, cess_rate=0.0)
    before = [trade(100_000, date(2024, 3, 1), date(2024, 7, 22))]
    after = [trade(100_000, date(2024, 3, 1), date(2024, 7, 23))]
    assert hist.tax_due(before) == pytest.approx(15_000)
    assert hist.tax_due(after) == pytest.approx(20_000)
    old_lt = [trade(200_000, date(2022, 1, 1), date(2023, 6, 1))]
    assert hist.tax_due(old_lt) == pytest.approx((200_000 - 100_000) * 0.10)
    # FY2024-25 gets the Rs 1.25 lakh exemption for the whole year.
    split_year = [trade(200_000, date(2022, 1, 1), date(2024, 6, 1))]
    assert hist.tax_due(split_year) == pytest.approx((200_000 - 125_000) * 0.10)


def test_pnl_used_when_taxable_gain_missing():
    assert BARE.tax_due([{"pnl": 10_000, "buy_date": date(2025, 5, 1),
                          "sell_date": date(2025, 6, 1)}]) == pytest.approx(2_000)
