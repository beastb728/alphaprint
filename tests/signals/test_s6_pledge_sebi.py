from datetime import date

from alphaprint.core.models import EventType, SignalKind
from alphaprint.core.timeutil import ist
from alphaprint.signals.base import close_of
from tests.signals.helpers import insider_buy, make_event, pledge, run

AT = ist(2024, 3, 4, 19, 0)


def s6(store, params=None):
    return run(store, date(2024, 3, 1), date(2024, 3, 31), codes=["S6"], params=params)


def order(public=AT, isin="INE000A01011", symbol="ABC", order_type="interim order"):
    payload = {"title": "Interim order in the matter of ABC Ltd", "order_type": order_type}
    return make_event(EventType.SEBI_ORDER, payload, public, isin=isin, symbol=symbol)


def test_pledge_creation_vetoes(store):
    ev = pledge(AT, extra={"pct_of_capital": 4.5})
    store.upsert_events([ev])
    out = s6(store)
    assert len(out) == 1
    sig = out[0]
    assert sig.kind is SignalKind.VETO and sig.as_of == AT
    assert sig.expires_at == close_of(date(2024, 5, 27))  # 60 weekday sessions
    assert sig.strength == 0.6
    assert sig.event_ids == [ev.event_id]
    assert "4.50% of capital" in sig.reason


def test_invocation_is_stronger(store):
    store.upsert_events([pledge(AT, action="invocation")])
    assert s6(store)[0].strength == 1.0


def test_release_is_not_a_signal(store):
    store.upsert_events([pledge(AT, action="release")])
    assert s6(store) == []


def test_insider_pledge_rows_count(store):
    store.upsert_events([insider_buy(AT, txn="pledge_invoke", mode="other")])
    out = s6(store)
    assert len(out) == 1 and out[0].strength == 1.0


def test_same_pledge_reported_twice_on_a_day_is_one_veto(store):
    store.upsert_events([pledge(AT), insider_buy(ist(2024, 3, 4, 20, 0), txn="pledge",
                                                 mode="other")])
    assert len(s6(store)) == 1


def test_small_creation_filter(store):
    store.upsert_events([pledge(AT, extra={"pct_of_capital": 0.2})])
    assert len(s6(store)) == 1
    assert s6(store, {"s6": {"min_pct_of_capital": 1.0}}) == []


def test_sebi_order_vetoes_for_longer(store):
    store.upsert_events([order()])
    out = s6(store)
    assert len(out) == 1
    assert out[0].expires_at.date() > date(2024, 8, 1)  # 120 sessions
    assert "SEBI interim order" in out[0].reason


def test_sebi_order_without_a_security_is_ignored(store):
    store.upsert_events([order(isin=None, symbol=None)])
    assert s6(store) == []


def test_sebi_order_type_filter(store):
    store.upsert_events([order(order_type="settlement order")])
    assert s6(store, {"s6": {"sebi_order_types": ["interim order"]}}) == []


def test_events_public_after_run_are_not_used(store):
    store.upsert_events([pledge(ist(2024, 4, 2, 9, 0), event_date=date(2024, 3, 20))])
    assert s6(store) == []
