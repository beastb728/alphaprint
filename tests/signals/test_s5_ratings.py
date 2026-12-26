from datetime import date

import pytest

from alphaprint.core.models import EventType, SignalKind
from alphaprint.core.timeutil import ist
from alphaprint.signals.base import close_of
from alphaprint.signals.ratings import falls_below_investment_grade, notches_down, parse_rating
from tests.signals.helpers import make_event, run

AT = ist(2024, 3, 4, 19, 0)


def rating(public=AT, action="downgrade", new="CARE D", old="CARE BB", agency="care", **extra):
    payload = {"agency": agency, "action": action, "new_rating": new, "old_rating": old,
               "instrument": "bank facilities", **extra}
    return make_event(EventType.RATING_ACTION, payload, public)


def s5(store, params=None):
    return run(store, date(2024, 3, 1), date(2024, 3, 31), codes=["S5"], params=params)


@pytest.mark.parametrize(("text", "parsed"), [
    ("CRISIL AA-/Stable", ("long", 3)),
    ("[ICRA]A1+", ("short", 0)),
    ("CARE BBB+; Negative", ("long", 7)),
    ("IND A-(CE)", ("long", 6)),
    ("BWR BB+", ("long", 10)),
    ("ACUITE B- ; ISSUER NOT COOPERATING*", ("long", 15)),
    ("CRISIL D", ("long", 19)),
    ("CARE A4", ("short", 7)),
    ("CRISIL PPMLD AA", ("long", 2)),
    ("Withdrawn", None),
    (None, None),
    ("CRISIL AAA+/Stable", None),  # off the scale: a source typo, not a crash
    ("CARE D-", None),
])
def test_parse_rating(text, parsed):
    assert parse_rating(text) == parsed


def test_notches_and_grade():
    assert notches_down("CRISIL AA", "CRISIL A+") == 2
    assert notches_down("CARE A1+", "CARE A2") == 3
    assert notches_down("CARE AA", "CARE A1") is None  # different scales
    assert falls_below_investment_grade("ICRA BBB-", "ICRA BB+")
    assert not falls_below_investment_grade("ICRA BBB", "ICRA BBB-")


def test_default_emits_veto_and_exit(store):
    ev = rating()
    store.upsert_events([ev])
    out = s5(store)
    assert [o.kind for o in out] == [SignalKind.EXIT, SignalKind.VETO]
    veto = out[1]
    assert veto.as_of == AT
    assert veto.expires_at == close_of(date(2024, 5, 27))  # 60 weekday sessions after 4 Mar
    assert veto.strength == 1.0
    assert veto.event_ids == [ev.event_id]
    assert "default" in veto.reason


def test_exit_can_be_turned_off(store):
    store.upsert_events([rating()])
    assert [o.kind for o in s5(store, {"s5": {"emit_exit": False}})] == [SignalKind.VETO]


def test_issuer_not_cooperating_by_action_or_text(store):
    store.upsert_events([
        rating(action="issuer_not_cooperating", new="CARE BB", old="CARE BB"),
        rating(public=ist(2024, 3, 6, 19, 0), action="reaffirm", agency="crisil",
               new="CRISIL B+; ISSUER NOT COOPERATING*", old="CRISIL B+"),
    ])
    vetoes = [o for o in s5(store) if o.kind is SignalKind.VETO]
    assert len(vetoes) == 2
    assert all("issuer_not_cooperating" in v.reason for v in vetoes)


def test_one_notch_cut_is_ignored_two_notches_veto(store):
    store.upsert_events([rating(new="CARE A", old="CARE A+")])
    assert s5(store) == []
    store.upsert_events([rating(public=ist(2024, 3, 8, 19, 0), new="CARE BBB+", old="CARE A")])
    vetoes = [o for o in s5(store) if o.kind is SignalKind.VETO]
    assert len(vetoes) == 1 and "downgrade 2 notches" in vetoes[0].reason


def test_notches_from_payload(store):
    store.upsert_events([rating(new="XYZ-unknown", old=None, notches=3)])
    assert any("downgrade 3 notches" in o.reason for o in s5(store))


def test_below_investment_grade_flag(store):
    store.upsert_events([rating(new="ICRA BB+", old="ICRA BBB-")])
    assert s5(store) == []
    assert s5(store, {"s5": {"veto_below_investment_grade": True}})


def test_upgrades_reaffirmations_and_watches_are_ignored(store):
    store.upsert_events([rating(action="upgrade", new="CARE A", old="CARE BBB"),
                         rating(action="reaffirm", new="CARE A", old="CARE A"),
                         rating(action="watch_negative", new="CARE A", old="CARE A")])
    assert s5(store) == []


def test_two_agencies_same_day_make_one_veto_next_day_another(store):
    store.upsert_events([rating(), rating(public=ist(2024, 3, 4, 21, 0), agency="icra",
                                          new="[ICRA]D", old="[ICRA]BB"),
                         rating(public=ist(2024, 3, 7, 18, 0), agency="crisil",
                                new="CRISIL D", old="CRISIL BB-")])
    vetoes = [o for o in s5(store) if o.kind is SignalKind.VETO]
    assert [v.as_of for v in vetoes] == [AT, ist(2024, 3, 7, 18, 0)]
    assert len(vetoes[0].event_ids) == 1  # the 21:00 ICRA action was not yet public at 19:00


def test_action_public_after_run_is_not_used(store):
    store.upsert_events([rating(public=ist(2024, 4, 1, 10, 0))])
    assert s5(store) == []
