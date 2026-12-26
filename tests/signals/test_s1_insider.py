from datetime import date

import pytest

from alphaprint.core.models import SignalKind
from alphaprint.core.timeutil import ist
from tests.signals.helpers import (
    ISIN,
    SYM,
    add_mcap,
    add_prices,
    insider_buy,
    path,
    pledge,
    run,
)

# 320 weekdays from 2023-01-02 end on 2024-03-22. Flat at 100 with 200,000 shares a day:
# Rs2 crore traded a day. 100m shares -> Rs1,000 crore, inside the Rs500-2,000 crore band.
FLAT = path((320, 100, 100))
VOLUME = 200_000
SHARES = 100_000_000
BUY_AT = ist(2024, 3, 22, 19, 0)
MARCH = (date(2024, 3, 1), date(2024, 3, 31))


def setup(store, closes=FLAT, volume=VOLUME, shares=SHARES, **kw):
    add_prices(store, closes, volume=volume, **kw)
    if shares:
        add_mcap(store, shares, isin=kw.get("isin", ISIN), symbol=kw.get("symbol", SYM))
    return store


@pytest.fixture
def stock(store):
    return setup(store)


def s1(store, params=None, start=MARCH[0], end=MARCH[1]):
    return run(store, start, end, codes=["S1"], params=params)


def test_promoter_buy_fires_a_long_entry(stock):
    ev = insider_buy(BUY_AT)
    stock.upsert_events([ev])
    out = s1(stock)
    assert len(out) == 1
    sig = out[0]
    assert sig.kind is SignalKind.LONG_ENTRY
    assert sig.signal_code == "S1"
    assert sig.as_of == BUY_AT
    assert sig.hold_days == 60
    assert sig.isin == ISIN and sig.symbol == SYM
    assert sig.event_ids == [ev.event_id]
    assert sig.strength == pytest.approx(0.7)
    assert "mcap ~Rs1,000cr" in sig.reason


def test_no_prior_fall_needed(stock):
    """The old gate required a fall first; flat prices now qualify."""
    stock.upsert_events([insider_buy(BUY_AT)])
    assert len(s1(stock)) == 1


@pytest.mark.parametrize("category", ["director", "kmp", "designated_person",
                                      "immediate_relative", "other"])
def test_non_promoter_buys_rank_higher(stock, category):
    stock.upsert_events([insider_buy(BUY_AT, category=category)])
    assert s1(stock)[0].strength == pytest.approx(1.0)


def test_promoter_group_is_a_promoter(stock):
    stock.upsert_events([insider_buy(BUY_AT, category="promoter_group")])
    assert s1(stock)[0].strength == pytest.approx(0.7)


def test_hold_days_is_a_parameter_within_20_to_60(stock):
    stock.upsert_events([insider_buy(BUY_AT)])
    assert s1(stock, {"s1": {"hold_days": 25}})[0].hold_days == 25
    with pytest.raises(ValueError):
        s1(stock, {"s1": {"hold_days": 90}})


@pytest.mark.parametrize("kwargs", [
    {"mode": "off_market"},
    {"mode": "preferential"},
    {"txn": "sell"},
    {"txn": "pledge"},
    {"category": "employee"},
    {"value": 0},
])
def test_only_open_market_buys_count(stock, kwargs):
    stock.upsert_events([insider_buy(BUY_AT, **kwargs)])
    assert s1(stock) == []


# -- prior return ---------------------------------------------------------------------------------
def test_steep_prior_fall_blocks(store):
    setup(store, path((250, 100, 100), (70, 100, 65)))  # about -35% over 63 sessions
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []
    assert len(s1(store, {"s1": {"min_prior_return": None}})) == 1


def test_moderate_fall_and_rise_both_qualify(store):
    setup(store, path((250, 100, 100), (70, 100, 85)))  # about -13%
    setup(store, path((250, 100, 100), (70, 100, 140)), isin="INE222C01033", symbol="UP")
    store.upsert_events([insider_buy(BUY_AT),
                         insider_buy(BUY_AT, isin="INE222C01033", symbol="UP")])
    assert {o.isin for o in s1(store)} == {ISIN, "INE222C01033"}


# -- size band ------------------------------------------------------------------------------------
@pytest.mark.parametrize(("shares", "fires"), [
    (40_000_000, False),   # Rs400 crore
    (60_000_000, True),    # Rs600 crore
    (190_000_000, True),   # Rs1,900 crore
    (250_000_000, False),  # Rs2,500 crore
])
def test_market_cap_band(store, shares, fires):
    setup(store, shares=shares)
    store.upsert_events([insider_buy(BUY_AT)])
    assert bool(s1(store)) is fires


def test_unknown_market_cap_skips_by_default(store):
    setup(store, shares=None)
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []
    assert len(s1(store, {"s1": {"require_market_cap": False}})) == 1


def test_estimate_from_holding_change_only_when_asked(store):
    setup(store, shares=None)
    # A 0.002-point move is too small to estimate shares from.
    store.upsert_events([insider_buy(BUY_AT, extra={"pre_pct": 50.0, "post_pct": 50.002})])
    assert s1(store) == []
    # 20,000 shares moved it 0.10 points -> 20m shares -> Rs200 crore: below the band.
    store.upsert_events([insider_buy(ist(2024, 3, 22, 20, 0), person="B",
                                     extra={"pre_pct": 10.0, "post_pct": 10.1})])
    assert s1(store, {"s1": {"estimate_market_cap": True, "min_market_cap_cr": 100}})


def test_market_cap_uses_latest_shares_times_last_close(store):
    # Shares sampled when the price was 100; the price has since doubled to 200.
    setup(store, path((250, 100, 100), (70, 100, 200)), shares=80_000_000)
    store.upsert_events([insider_buy(BUY_AT)])
    out = s1(store)
    assert len(out) == 1
    assert "mcap ~Rs1,600cr" in out[0].reason


def test_market_cap_sample_after_the_buy_is_not_used(store):
    setup(store, shares=None)
    add_mcap(store, SHARES, day=date(2024, 3, 25))
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []


# -- liquidity and guards -------------------------------------------------------------------------
def test_s1_liquidity_floor_is_one_crore(store):
    setup(store, volume=60_000)  # Rs60 lakh a day: above the shared floor, below S1's
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []
    assert len(s1(store, {"s1": {"min_median_value_inr": 5_000_000}})) == 1


def test_penny_stock_floor(store):
    setup(store, [c / 20 for c in FLAT], volume=4_000_000, shares=SHARES * 20)
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []


def test_stale_prices_fail_liquidity(stock):
    # Prices end on 2024-03-22; a buy two months later finds no recent sessions traded.
    stock.upsert_events([insider_buy(ist(2024, 5, 24, 19, 0))])
    assert s1(stock, start=date(2024, 5, 1), end=date(2024, 5, 31)) == []


def test_recent_pledge_creation_blocks(stock):
    stock.upsert_events([insider_buy(BUY_AT), pledge(ist(2024, 2, 20, 18, 0))])
    assert s1(stock) == []


def test_insider_pledge_txn_blocks(stock):
    stock.upsert_events([insider_buy(BUY_AT),
                         insider_buy(ist(2024, 3, 10, 18, 0), txn="pledge", mode="other")])
    assert s1(stock) == []


def test_old_pledge_or_release_does_not_block(stock):
    stock.upsert_events([insider_buy(BUY_AT), pledge(ist(2023, 11, 1, 18, 0)),
                         pledge(ist(2024, 3, 1, 18, 0), action="release")])
    assert len(s1(stock)) == 1


def test_min_value_is_a_parameter_summed_across_insiders(stock):
    stock.upsert_events([insider_buy(BUY_AT, value=600_000, person="A"),
                         insider_buy(ist(2024, 3, 22, 20, 0), value=600_000, person="B")])
    out = s1(stock, {"s1": {"min_value_inr": 1_000_000}})
    assert len(out) == 1
    assert out[0].as_of == ist(2024, 3, 22, 20, 0)
    assert len(out[0].event_ids) == 2


def test_cross_source_copies_count_once(stock):
    nse = insider_buy(BUY_AT, value=900_000, source="nse_pit", person="A")
    bse = insider_buy(ist(2024, 3, 22, 20, 30), value=900_000, source="bse_pit", person="A",
                      isin=ISIN, symbol=None)
    stock.upsert_events([nse, bse])
    # 9 lakh reported twice is still 9 lakh: below a Rs10 lakh floor.
    assert s1(stock, {"s1": {"min_value_inr": 1_000_000}}) == []


# -- rearm ----------------------------------------------------------------------------------------
def test_rearm_keeps_one_entry_per_stock_per_window(store):
    setup(store, path((360, 100, 100)))  # ends 2024-05-17
    store.upsert_events([insider_buy(ist(2024, 3, 20, 19, 0)),
                         insider_buy(ist(2024, 3, 22, 19, 0)),
                         insider_buy(ist(2024, 5, 10, 19, 0))])
    out = s1(store, start=date(2024, 3, 1), end=date(2024, 5, 31))
    assert [o.as_of for o in out] == [ist(2024, 3, 20, 19, 0), ist(2024, 5, 10, 19, 0)]


def test_rearm_sees_entries_before_the_run_start(store):
    setup(store, path((360, 100, 100)))
    store.upsert_events([insider_buy(ist(2024, 3, 20, 19, 0)),
                         insider_buy(ist(2024, 4, 2, 19, 0))])
    assert s1(store, start=date(2024, 4, 1), end=date(2024, 4, 30)) == []


# -- point in time -------------------------------------------------------------------------------
def test_same_day_crash_bar_is_not_used_before_it_is_published(store):
    setup(store, path((319, 100, 100)) + [60.0])  # a -40% bar dated 2024-03-22
    store.upsert_events([insider_buy(ist(2024, 3, 22, 11, 0))])
    assert len(s1(store)) == 1  # at 11:00 only the flat bars up to 2024-03-21 are public


def test_same_day_crash_bar_is_used_after_it_is_published(store):
    setup(store, path((319, 100, 100)) + [60.0])
    store.upsert_events([insider_buy(ist(2024, 3, 22, 19, 0))])
    assert s1(store) == []


def test_later_price_falls_are_not_used(store):
    # Flat until the buy, crash afterwards: the fall is in the future, so the buy qualifies.
    setup(store, path((310, 100, 100), (30, 100, 50)))
    store.upsert_events([insider_buy(ist(2024, 3, 8, 19, 0))])
    assert len(s1(store)) == 1


def test_pledge_made_public_after_the_buy_does_not_block(stock):
    late = pledge(ist(2024, 3, 25, 18, 0), event_date=date(2024, 3, 1))
    stock.upsert_events([insider_buy(BUY_AT), late])
    assert len(s1(stock)) == 1


def test_as_of_is_the_disclosure_not_the_trade_date(stock):
    ev = insider_buy(BUY_AT, event_date=date(2024, 3, 12), extra={"txn_from": "2024-03-12"})
    stock.upsert_events([ev])
    assert s1(stock)[0].as_of == BUY_AT


def test_buy_public_after_the_run_is_not_used(stock):
    stock.upsert_events([insider_buy(ist(2024, 4, 1, 9, 0), event_date=date(2024, 3, 20))])
    assert s1(stock) == []


# -- insider-sell veto -----------------------------------------------------------------------------
def sell(public, category="promoter", person="Seller", mode="market"):
    return insider_buy(public, txn="sell", mode=mode, category=category, person=person)


def test_promoter_sell_in_prior_30_days_vetoes(stock):
    stock.upsert_events([insider_buy(BUY_AT), sell(ist(2024, 3, 12, 18, 0))])
    assert s1(stock) == []
    assert len(s1(stock, {"s1": {"sell_veto": False}})) == 1


def test_promoter_group_sell_vetoes(stock):
    stock.upsert_events([insider_buy(BUY_AT),
                         sell(ist(2024, 3, 1, 18, 0), category="promoter_group")])
    assert s1(stock) == []


def test_promoter_sell_older_than_30_days_does_not_veto(stock):
    stock.upsert_events([insider_buy(BUY_AT), sell(ist(2024, 2, 15, 18, 0))])
    assert len(s1(stock)) == 1


def test_director_sell_earlier_does_not_veto(stock):
    stock.upsert_events([insider_buy(BUY_AT), sell(ist(2024, 3, 12, 18, 0), category="director")])
    assert len(s1(stock)) == 1


def test_any_insider_sell_on_the_same_day_vetoes(stock):
    stock.upsert_events([insider_buy(BUY_AT),
                         sell(ist(2024, 3, 22, 12, 0), category="designated_person")])
    assert s1(stock) == []
    assert len(s1(stock, {"s1": {"sell_veto_same_day": False}})) == 1


def test_sell_public_after_the_buy_is_not_seen(stock):
    stock.upsert_events([insider_buy(BUY_AT), sell(ist(2024, 3, 22, 21, 0))])
    assert len(s1(stock)) == 1


def test_esop_mode_sell_does_not_veto(stock):
    stock.upsert_events([insider_buy(BUY_AT), sell(ist(2024, 3, 12, 18, 0), mode="esop")])
    assert len(s1(stock)) == 1


def test_sell_of_recent_esop_shares_does_not_veto(stock):
    stock.upsert_events([
        insider_buy(BUY_AT),
        insider_buy(ist(2023, 12, 1, 18, 0), mode="esop", person="Seller"),  # ESOP grant
        sell(ist(2024, 3, 12, 18, 0), person="Seller"),
    ])
    assert len(s1(stock)) == 1


def test_esop_grant_older_than_a_year_does_not_excuse_the_sell(stock):
    stock.upsert_events([
        insider_buy(BUY_AT),
        insider_buy(ist(2022, 12, 1, 18, 0), mode="esop", person="Seller"),
        sell(ist(2024, 3, 12, 18, 0), person="Seller"),
    ])
    assert s1(stock) == []
