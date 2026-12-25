from datetime import date

import pytest

from alphaprint.core.models import EventType, SignalKind
from alphaprint.core.timeutil import ist
from alphaprint.signals.base import close_of
from alphaprint.signals.s4_anchor_unlock import fpi_share
from tests.signals.helpers import add_prices, make_event, path, run

LISTED_AT = ist(2024, 2, 12, 20, 0)
FPI = {"name": "Foreign Fund", "category": "fpi", "shares": 600}
MF = {"name": "Local MF", "category": "mf", "shares": 400}


def anchor(public=LISTED_AT, size=180.0, anchors=(FPI, MF), lock30="2024-03-15", **kw):
    payload = {"issue_size_cr": size, "anchor_investors": list(anchors),
               "listing_date": "2024-02-14", "lockin_30_end": lock30,
               "lockin_90_end": "2024-05-14"}
    return make_event(EventType.IPO_ANCHOR, payload, public, **kw)


def s4(store, start=date(2024, 3, 1), end=date(2024, 3, 31), params=None):
    return run(store, start, end, codes=["S4"], params=params)


def test_veto_covers_day_before_unlock_to_four_sessions_after(store):
    ev = anchor()
    store.upsert_events([ev])
    out = s4(store)
    assert len(out) == 1
    sig = out[0]
    assert sig.kind is SignalKind.VETO
    assert sig.as_of == ist(2024, 3, 14, 8, 30)  # before the open of the day before (Fri 15th)
    assert sig.expires_at == close_of(date(2024, 3, 21))  # 18, 19, 20, 21
    assert sig.event_ids == [ev.event_id]
    assert sig.strength == pytest.approx(1.0)  # small issue, 60% FPI


def test_holidays_from_the_price_calendar_are_skipped(store):
    # 2024-03-14 and 2024-03-19 have no bars (holidays): the window shifts around them.
    add_prices(store, path((70, 100, 100)), start=date(2024, 1, 1),
               skip={date(2024, 3, 14), date(2024, 3, 19)})
    store.upsert_events([anchor()])
    sig = s4(store)[0]
    assert sig.as_of == ist(2024, 3, 13, 8, 30)
    assert sig.expires_at == close_of(date(2024, 3, 22))


def test_strength_scales_with_small_issue_and_fpi_share(store):
    store.upsert_events([anchor(size=1_200.0, anchors=[MF])])
    assert s4(store)[0].strength == pytest.approx(0.5)


def test_fpi_share_by_shares_or_count():
    assert fpi_share({"anchor_investors": [FPI, MF]}) == pytest.approx(0.6)
    assert fpi_share({"anchor_investors": [{"category": "fpi"}, {"category": "mf"},
                                           {"category": "insurance"}]}) == pytest.approx(1 / 3)
    assert fpi_share({"anchor_investors": []}) is None


def test_ninety_day_unlock_is_off_by_default(store):
    store.upsert_events([anchor()])
    may = (date(2024, 5, 1), date(2024, 5, 31))
    assert s4(store, *may) == []
    out = s4(store, *may, params={"s4": {"include_90": True}})
    assert len(out) == 1 and "90-day" in out[0].reason


def test_anchor_book_public_late_starts_veto_when_public(store):
    store.upsert_events([anchor(public=ist(2024, 3, 18, 19, 0))])
    sig = s4(store)[0]
    assert sig.as_of == ist(2024, 3, 18, 19, 0)
    assert sig.expires_at == close_of(date(2024, 3, 21))


def test_anchor_book_public_after_window_is_not_used(store):
    store.upsert_events([anchor(public=ist(2024, 3, 25, 19, 0))])
    assert s4(store) == []


def test_window_outside_the_run_is_not_emitted(store):
    store.upsert_events([anchor()])
    assert s4(store, date(2024, 2, 1), date(2024, 2, 29)) == []
