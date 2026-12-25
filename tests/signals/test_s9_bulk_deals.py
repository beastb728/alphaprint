from datetime import date

from alphaprint.core.models import EventType, SignalKind
from alphaprint.core.timeutil import ist
from alphaprint.signals.base import RunContext, close_of
from alphaprint.signals.params import SignalParams
from alphaprint.signals.s9_bulk_deals import S9BulkDeals
from tests.signals.helpers import make_event, run

DEAL_DAY = date(2024, 3, 4)
AT = ist(2024, 3, 4, 21, 0)  # NSE publishes bulk deals by 21:00 on the trade date


def deal(public=AT, side="buy", client="Alpha Traders LLP", qty=600_000, block=False, **kw):
    payload = {"client_name": client, "side": side, "quantity": qty, "price": 101.5}
    etype = EventType.BLOCK_DEAL if block else EventType.BULK_DEAL
    return make_event(etype, payload, public, event_date=kw.pop("event_date", DEAL_DAY), **kw)


def s9(store, params=None):
    return run(store, date(2024, 3, 1), date(2024, 3, 31), codes=["S9"], params=params)


def test_bulk_buy_vetoes_days_one_to_five(store):
    ev = deal()
    store.upsert_events([ev])
    out = s9(store)
    assert len(out) == 1
    sig = out[0]
    assert sig.kind is SignalKind.VETO and sig.as_of == AT
    assert sig.expires_at == close_of(date(2024, 3, 11))  # day +5 after Mon 4 Mar
    assert sig.event_ids == [ev.event_id]


def test_sell_side_is_ignored(store):
    store.upsert_events([deal(side="sell")])
    assert s9(store) == []


def test_buy_only_rule_drops_same_day_churn(store):
    store.upsert_events([deal(), deal(side="sell", qty=590_000)])
    assert s9(store) == []
    assert len(s9(store, {"s9": {"require_buy_only": False}})) == 1


def test_several_buyers_make_one_veto(store):
    store.upsert_events([deal(), deal(client="Beta Capital", qty=700_000)])
    out = s9(store)
    assert len(out) == 1 and len(out[0].event_ids) == 2


def test_nse_and_bse_copies_count_once(store):
    store.upsert_events([deal(source="nse_bulk"), deal(source="bse_bulk", public=ist(2024, 3, 4,
                                                                                  22, 0))])
    out = s9(store)
    assert len(out) == 1 and len(out[0].event_ids) == 1


def test_block_deals_off_by_default(store):
    store.upsert_events([deal(block=True)])
    assert s9(store) == []
    assert len(s9(store, {"s9": {"include_block_deals": True}})) == 1


def test_buyer_patterns(store):
    store.upsert_events([deal(client="Long Only Fund FPI")])
    assert s9(store, {"s9": {"buyer_exclude_patterns": ["fpi$"]}}) == []
    assert s9(store, {"s9": {"buyer_include_patterns": ["traders"]}}) == []
    assert len(s9(store, {"s9": {"buyer_include_patterns": ["fund"]}})) == 1


def test_custom_buyer_filter_hook(store):
    store.upsert_events([deal(client="Alpha Traders LLP"), deal(client="Gamma",
                                                                isin="INE111B01022",
                                                                symbol="XYZ")])
    ctx = RunContext.for_dates(store, date(2024, 3, 1), date(2024, 3, 31), SignalParams())
    out = S9BulkDeals(buyer_filter=lambda name, payload: name.startswith("Gamma")).run(ctx)
    assert [o.isin for o in out] == ["INE111B01022"]


def test_first_day_parameter_allows_day_one(store):
    store.upsert_events([deal()])
    sig = s9(store, {"s9": {"first_day": 2}})[0]
    assert sig.as_of == ist(2024, 3, 6, 8, 30)
    assert sig.expires_at == close_of(date(2024, 3, 11))


def test_late_disclosure_starts_at_first_public(store):
    store.upsert_events([deal(public=ist(2024, 3, 6, 10, 0))])
    sig = s9(store)[0]
    assert sig.as_of == ist(2024, 3, 6, 10, 0)
    assert sig.expires_at == close_of(date(2024, 3, 11))


def test_deal_public_after_its_window_is_dropped(store):
    store.upsert_events([deal(public=ist(2024, 3, 12, 10, 0))])
    assert s9(store) == []
