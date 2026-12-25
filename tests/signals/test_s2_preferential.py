from datetime import date

import pytest

from alphaprint.core.models import EventType, SignalKind
from alphaprint.core.timeutil import ist
from tests.signals.helpers import (
    ISIN,
    ISIN2,
    SYM,
    SYM2,
    add_prices,
    make_event,
    pledge,
    run,
    zigzag,
)

AT = ist(2024, 3, 22, 19, 0)
MARCH = (date(2024, 3, 1), date(2024, 3, 31))
PROMOTER = {"name": "Promoter One", "category": "promoter", "shares": 1_000_000}
OUTSIDER = {"name": "Some Fund", "category": "non_promoter", "shares": 500_000}


def allotment(public=AT, stage="board_approval", allottees=(PROMOTER, OUTSIDER), *,
              event_date=None, isin=ISIN, symbol=SYM, **extra):
    payload = {"stage": stage, "allottees": list(allottees), "shares": 1_500_000, "price": 95.0}
    payload.update(extra)
    return make_event(EventType.PREFERENTIAL_ALLOTMENT, payload, public, event_date=event_date,
                      isin=isin, symbol=symbol)


@pytest.fixture
def calm(store):
    add_prices(store, zigzag(320, 100, 0.01))  # about 1% daily vol, about Rs1 crore a day
    return store


def s2(store, params=None):
    return run(store, *MARCH, codes=["S2"], params=params)


def test_promoter_allotment_in_a_calm_small_stock_fires(calm):
    ev = allotment()
    calm.upsert_events([ev])
    out = s2(calm)
    assert len(out) == 1
    sig = out[0]
    assert sig.kind is SignalKind.LONG_ENTRY
    assert sig.as_of == AT
    assert sig.hold_days == 15
    assert sig.event_ids == [ev.event_id]
    assert "promoters take 67%" in sig.reason


@pytest.mark.parametrize("stage", ["board_approval", "egm_notice"])
def test_first_notice_stages_fire(calm, stage):
    calm.upsert_events([allotment(stage=stage)])
    assert len(s2(calm)) == 1


@pytest.mark.parametrize("stage", ["shareholder_approval", "in_principle", "allotment"])
def test_late_stages_do_not_fire(calm, stage):
    calm.upsert_events([allotment(stage=stage)])
    assert s2(calm) == []


def test_later_stage_of_the_same_allotment_does_not_refire(calm):
    calm.upsert_events([allotment(ist(2024, 3, 5, 19, 0)),
                        allotment(ist(2024, 3, 20, 19, 0), stage="egm_notice")])
    out = s2(calm)
    assert [o.as_of for o in out] == [ist(2024, 3, 5, 19, 0)]


def test_non_promoter_allotment_does_not_fire(calm):
    calm.upsert_events([allotment(allottees=[OUTSIDER])])
    assert s2(calm) == []


def test_high_volatility_does_not_fire(store):
    add_prices(store, zigzag(320, 100, 0.05))
    store.upsert_events([allotment()])
    assert s2(store) == []


def test_large_market_cap_does_not_fire(calm):
    calm.upsert_events([allotment(market_cap_cr=40_000)])
    assert s2(calm) == []


def test_heavy_turnover_proxy_for_size(store):
    add_prices(store, zigzag(320, 100, 0.01), volume=10_000_000)  # about Rs100 crore a day
    store.upsert_events([allotment()])
    assert s2(store) == []


def test_owner_manager_and_warrant_adjust_strength(calm):
    third = ("INE333D01044", "WRT")
    for isin, sym in ((ISIN2, SYM2), third):
        add_prices(calm, zigzag(320, 100, 0.01), isin=isin, symbol=sym)
    minority = [{"name": "P", "category": "promoter", "shares": 100},
                {"name": "F", "category": "non_promoter", "shares": 900}]
    calm.upsert_events([
        allotment(),
        allotment(allottees=minority, isin=ISIN2, symbol=SYM2),
        allotment(instrument="warrant", isin=third[0], symbol=third[1]),
    ])
    strength = {o.isin: o.strength for o in s2(calm)}
    assert strength[ISIN] - strength[ISIN2] == pytest.approx(0.2)
    assert strength[ISIN] - strength[third[0]] == pytest.approx(0.1)


def test_recent_pledge_creation_blocks(calm):
    calm.upsert_events([allotment(), pledge(ist(2024, 3, 1, 18, 0))])
    assert s2(calm) == []
    assert len(s2(calm, {"s2": {"apply_pledge_guard": False}})) == 1


def test_hold_days_bounds():
    from alphaprint.signals.params import SignalParams

    assert SignalParams.from_dict({"s2": {"hold_days": 12}}).s2.hold_days == 12
    with pytest.raises(ValueError):
        SignalParams.from_dict({"s2": {"hold_days": 40}})


def test_allotment_public_after_run_is_not_used(calm):
    calm.upsert_events([allotment(ist(2024, 4, 2, 9, 0))])
    assert s2(calm) == []


def test_earlier_notice_public_only_later_does_not_suppress(calm):
    # The board notice was collected late (public after the EGM notice): the EGM notice fires.
    egm = allotment(ist(2024, 3, 10, 19, 0), stage="egm_notice")
    board = allotment(ist(2024, 3, 25, 19, 0), event_date=date(2024, 3, 1))
    calm.upsert_events([egm, board])
    out = s2(calm)
    assert [o.as_of for o in out] == [ist(2024, 3, 10, 19, 0)]
