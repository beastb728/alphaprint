from datetime import date

import pytest

from alphaprint.core.models import SignalKind
from alphaprint.core.timeutil import ist
from tests.signals.helpers import ISIN, SYM, add_prices, insider_buy, path, pledge, run

# 320 weekdays from 2023-01-02 end on 2024-03-22: flat at 100, then a 70-bar slide to 80.
FALLING = path((250, 100, 100), (70, 100, 80))
BUY_AT = ist(2024, 3, 22, 19, 0)
MARCH = (date(2024, 3, 1), date(2024, 3, 31))


@pytest.fixture
def falling(store):
    add_prices(store, FALLING)
    return store


def s1(store, params=None, start=MARCH[0], end=MARCH[1]):
    return run(store, start, end, codes=["S1"], params=params)


def test_promoter_buy_after_a_fall_fires_a_long_entry(falling):
    ev = insider_buy(BUY_AT)
    falling.upsert_events([ev])
    out = s1(falling)
    assert len(out) == 1
    sig = out[0]
    assert sig.kind is SignalKind.LONG_ENTRY
    assert sig.signal_code == "S1"
    assert sig.as_of == BUY_AT
    assert sig.hold_days == 40
    assert sig.isin == ISIN and sig.symbol == SYM
    assert sig.event_ids == [ev.event_id]
    assert 0.3 < sig.strength <= 1.0
    assert "first buy" in sig.reason


def test_hold_days_is_a_parameter_within_20_to_60(falling):
    falling.upsert_events([insider_buy(BUY_AT)])
    assert s1(falling, {"s1": {"hold_days": 25}})[0].hold_days == 25
    with pytest.raises(ValueError):
        s1(falling, {"s1": {"hold_days": 90}})


def test_no_signal_without_a_prior_drawdown(store):
    add_prices(store, path((320, 100, 100)))
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []


def test_drawdown_threshold_is_a_parameter(store):
    add_prices(store, path((250, 100, 100), (70, 100, 97)))  # about -2.6% over 63 sessions
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []
    assert len(s1(store, {"s1": {"max_prior_return": 0.0}})) == 1


@pytest.mark.parametrize("kwargs", [
    {"value": 900_000},  # under Rs10 lakh
    {"mode": "off_market"},
    {"mode": "preferential"},
    {"txn": "sell"},
    {"txn": "pledge"},
    {"category": "employee"},
    {"category": "immediate_relative"},
])
def test_only_qualifying_open_market_buys_count(falling, kwargs):
    falling.upsert_events([insider_buy(BUY_AT, **kwargs)])
    assert s1(falling) == []


@pytest.mark.parametrize("category", ["promoter", "promoter_group", "director", "kmp"])
def test_each_insider_category_counts(falling, category):
    falling.upsert_events([insider_buy(BUY_AT, category=category)])
    assert len(s1(falling)) == 1


def test_min_value_is_summed_across_insiders_on_the_day(falling):
    falling.upsert_events([insider_buy(BUY_AT, value=600_000, person="A"),
                           insider_buy(ist(2024, 3, 22, 20, 0), value=600_000, person="B")])
    out = s1(falling)
    assert len(out) == 1
    assert out[0].as_of == ist(2024, 3, 22, 20, 0)
    assert len(out[0].event_ids) == 2


def test_recent_pledge_creation_blocks(falling):
    falling.upsert_events([insider_buy(BUY_AT), pledge(ist(2024, 2, 20, 18, 0))])
    assert s1(falling) == []


def test_insider_pledge_txn_blocks(falling):
    falling.upsert_events([insider_buy(BUY_AT),
                           insider_buy(ist(2024, 3, 10, 18, 0), txn="pledge", mode="other")])
    assert s1(falling) == []


def test_old_pledge_or_release_does_not_block(falling):
    falling.upsert_events([insider_buy(BUY_AT), pledge(ist(2023, 11, 1, 18, 0)),
                           pledge(ist(2024, 3, 1, 18, 0), action="release")])
    assert len(s1(falling)) == 1


def test_liquidity_floor(store):
    add_prices(store, FALLING, volume=1_000)  # about Rs0.8-1 lakh a day
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []


def test_penny_stock_floor(store):
    add_prices(store, [c / 20 for c in FALLING], volume=2_000_000)  # Rs4-5 a share
    store.upsert_events([insider_buy(BUY_AT)])
    assert s1(store) == []


def test_stale_prices_fail_liquidity(falling):
    # Prices end on 2024-03-22; a buy two months later finds no recent sessions traded.
    falling.upsert_events([insider_buy(ist(2024, 5, 24, 19, 0))])
    assert s1(falling, start=date(2024, 5, 1), end=date(2024, 5, 31)) == []


def test_first_buy_bonus(store):
    add_prices(store, FALLING)
    store.upsert_events([insider_buy(BUY_AT)])
    fresh = s1(store)[0].strength
    store.upsert_events([insider_buy(ist(2023, 9, 1, 19, 0), person="Promoter Two")])
    repeat = s1(store)[0].strength
    assert fresh - repeat == pytest.approx(0.10)


def test_cluster_bonus(store):
    add_prices(store, FALLING)
    store.upsert_events([insider_buy(BUY_AT, value=2_000_000)])
    single = s1(store)[0].strength
    store2_events = [insider_buy(BUY_AT, value=1_000_000, person="A", isin="INE222C01033",
                                 symbol="CLU"),
                     insider_buy(BUY_AT, value=1_000_000, person="B", isin="INE222C01033",
                                 symbol="CLU")]
    add_prices(store, FALLING, symbol="CLU", isin="INE222C01033")
    store.upsert_events(store2_events)
    by_isin = {o.isin: o for o in s1(store)}
    assert by_isin["INE222C01033"].strength - single == pytest.approx(0.05)
    assert "2 insider(s)" in by_isin["INE222C01033"].reason


def test_rearm_keeps_one_entry_per_stock_per_window(store):
    add_prices(store, path((250, 100, 100), (110, 100, 70)))  # ends 2024-05-17
    store.upsert_events([insider_buy(ist(2024, 3, 20, 19, 0)),
                         insider_buy(ist(2024, 3, 22, 19, 0)),
                         insider_buy(ist(2024, 5, 10, 19, 0))])
    out = s1(store, start=date(2024, 3, 1), end=date(2024, 5, 31))
    assert [o.as_of for o in out] == [ist(2024, 3, 20, 19, 0), ist(2024, 5, 10, 19, 0)]


def test_rearm_sees_entries_before_the_run_start(store):
    add_prices(store, path((250, 100, 100), (110, 100, 70)))
    store.upsert_events([insider_buy(ist(2024, 3, 20, 19, 0)),
                         insider_buy(ist(2024, 4, 2, 19, 0))])
    assert s1(store, start=date(2024, 4, 1), end=date(2024, 4, 30)) == []


def test_cross_source_copies_count_once(falling):
    nse = insider_buy(BUY_AT, value=900_000, source="nse_pit", person="A")
    bse = insider_buy(ist(2024, 3, 22, 20, 30), value=900_000, source="bse_pit", person="A",
                      isin=ISIN, symbol=None)
    falling.upsert_events([nse, bse])
    # 9 lakh reported twice is still 9 lakh: below the Rs10 lakh floor.
    assert s1(falling) == []


def test_large_cap_gate_uses_explicit_market_cap(falling):
    falling.upsert_events([insider_buy(BUY_AT, extra={"market_cap_cr": 250_000})])
    assert s1(falling) == []


def test_market_cap_estimated_from_holding_change(falling):
    # 20,000 shares moved the holding 0.10 points -> 20m shares -> about Rs160 crore.
    falling.upsert_events([insider_buy(BUY_AT, extra={"pre_pct": 50.0, "post_pct": 50.1})])
    out = s1(falling)
    assert len(out) == 1
    assert "mcap ~Rs160cr" in out[0].reason


# -- point in time -------------------------------------------------------------------------------
def test_same_day_bar_is_not_used_before_it_is_published(store):
    add_prices(store, path((319, 100, 100)) + [70.0])  # the crash bar is dated 2024-03-22
    store.upsert_events([insider_buy(ist(2024, 3, 22, 11, 0))])
    assert s1(store) == []  # at 11:00 only the flat bars up to 2024-03-21 are public


def test_same_day_bar_is_used_after_it_is_published(store):
    add_prices(store, path((319, 100, 100)) + [70.0])
    store.upsert_events([insider_buy(ist(2024, 3, 22, 19, 0))])
    assert len(s1(store)) == 1


def test_later_price_falls_are_not_used(store):
    # Flat until the buy, crash afterwards: the drawdown is in the future, so no signal.
    add_prices(store, path((310, 100, 100), (30, 100, 60)))
    store.upsert_events([insider_buy(ist(2024, 3, 8, 19, 0))])
    assert s1(store) == []


def test_pledge_made_public_after_the_buy_does_not_block(falling):
    late = pledge(ist(2024, 3, 25, 18, 0), event_date=date(2024, 3, 1))
    falling.upsert_events([insider_buy(BUY_AT), late])
    assert len(s1(falling)) == 1


def test_as_of_is_the_disclosure_not_the_trade_date(falling):
    ev = insider_buy(BUY_AT, event_date=date(2024, 3, 12), extra={"txn_from": "2024-03-12"})
    falling.upsert_events([ev])
    assert s1(falling)[0].as_of == BUY_AT


def test_buy_public_after_the_run_is_not_used(falling):
    falling.upsert_events([insider_buy(ist(2024, 4, 1, 9, 0), event_date=date(2024, 3, 20))])
    assert s1(falling) == []
