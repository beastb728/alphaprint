import itertools
from datetime import date

from alphaprint.core.models import EventType, SignalKind
from alphaprint.core.timeutil import ist
from alphaprint.signals.base import close_of
from tests.signals.helpers import ISIN, add_prices, make_event, path, run

ENTRY_AT = ist(2024, 3, 4, 19, 0)  # Monday evening; no prices loaded, so weekdays trade
MARCH_APRIL = (date(2024, 3, 1), date(2024, 4, 30))


def surv(public, list_name="asm_st", action="entry", effective="2024-03-05", source="test",
         **extra):
    payload = {"list_name": list_name, "action": action, "effective_date": effective, **extra}
    return make_event(EventType.SURVEILLANCE_CHANGE, payload, public, source=source)


def s3(store, start=MARCH_APRIL[0], end=MARCH_APRIL[1], params=None):
    return run(store, start, end, codes=["S3"], params=params)


def test_asm_entry_vetoes_from_announcement_and_renews_to_max_days(store):
    ev = surv(ENTRY_AT)
    store.upsert_events([ev])
    out = s3(store)
    assert all(o.kind is SignalKind.VETO and o.signal_code == "S3" for o in out)
    assert out[0].as_of == ENTRY_AT
    assert out[0].expires_at == close_of(date(2024, 3, 11))
    assert [o.as_of for o in out[1:]] == [ist(2024, 3, 11, 8, 30), ist(2024, 3, 18, 8, 30),
                                          ist(2024, 3, 25, 8, 30), ist(2024, 4, 1, 8, 30)]
    # asm_st lasts at most 20 sessions after the effective date (2024-03-05) -> 2024-04-02.
    assert out[-1].expires_at == close_of(date(2024, 4, 2))
    assert all(o.event_ids == [ev.event_id] for o in out)
    # Slices overlap or touch: there is no gap in the veto.
    for a, b in itertools.pairwise(out):
        assert b.as_of <= a.expires_at


def test_exit_ends_the_veto_at_the_next_renewal(store):
    store.upsert_events([surv(ENTRY_AT),
                         surv(ist(2024, 3, 13, 19, 0), action="exit", effective="2024-03-14")])
    out = s3(store)
    assert len(out) == 2
    assert out[-1].expires_at == close_of(date(2024, 3, 18))


def test_exit_counts_only_once_in_effect(store):
    store.upsert_events([surv(ENTRY_AT),
                         surv(ist(2024, 3, 13, 19, 0), action="exit", effective="2024-03-26")])
    out = s3(store)
    assert out[-1].expires_at == close_of(date(2024, 4, 1))


def test_exit_public_later_is_not_known_earlier(store):
    store.upsert_events([surv(ENTRY_AT),
                         surv(ist(2024, 3, 13, 19, 0), action="exit", effective="2024-03-14")])
    short = s3(store, end=date(2024, 3, 12))
    long = [o for o in s3(store) if o.as_of <= ist(2024, 3, 12, 23, 59)]
    assert [(o.as_of, o.expires_at) for o in short] == [(o.as_of, o.expires_at) for o in long]
    assert short[-1].expires_at == close_of(date(2024, 3, 18))  # still vetoed past the 12th


def test_run_starting_mid_veto_gets_the_live_renewals(store):
    store.upsert_events([surv(ENTRY_AT)])
    out = s3(store, start=date(2024, 3, 15), end=date(2024, 3, 31))
    assert [o.as_of for o in out] == [ist(2024, 3, 18, 8, 30), ist(2024, 3, 25, 8, 30)]


def test_lists_and_their_max_days(store):
    store.upsert_events([surv(ENTRY_AT, list_name="gsm", effective="2024-03-18")])
    out = s3(store, end=date(2024, 12, 31))
    assert out[0].as_of == ENTRY_AT  # vetoed from the announcement, ten days before effect
    assert out[-1].expires_at.date() > date(2024, 8, 20)  # 120 sessions after 2024-03-18


def test_esm_is_not_on_by_default(store):
    store.upsert_events([surv(ENTRY_AT, list_name="esm")])
    assert s3(store) == []
    assert s3(store, params={"s3": {"lists": ["asm_st", "asm_lt", "gsm", "esm"]}})


def test_stage_change_restarts_the_clock(store):
    store.upsert_events([surv(ENTRY_AT, list_name="gsm"),
                         surv(ist(2024, 3, 13, 19, 0), list_name="gsm", action="stage_change",
                              stage="II")])
    out = s3(store)
    reasons = [o.reason for o in out]
    assert reasons[0].startswith("gsm entry")
    assert any(r.startswith("gsm stage_change (stage II)") for r in reasons)
    # The first chain stops renewing once superseded.
    first_chain = [o for o in out if o.reason.startswith("gsm entry")]
    assert max(o.as_of for o in first_chain) < ist(2024, 3, 13, 19, 0)


def test_nse_and_bse_copies_make_one_chain(store):
    store.upsert_events([surv(ENTRY_AT, source="nse_surv"),
                         surv(ist(2024, 3, 4, 20, 0), source="bse_surv")])
    out = s3(store)
    assert len(out) == 5
    assert out[0].as_of == ENTRY_AT


def test_run_up_before_entry_raises_strength(store):
    add_prices(store, path((40, 100, 100), (6, 100, 125)), start=date(2024, 1, 1))
    store.upsert_events([surv(ENTRY_AT)])
    assert s3(store)[0].strength == 1.0


def test_no_run_up_gives_base_strength(store):
    add_prices(store, path((46, 100, 100)), start=date(2024, 1, 1))
    store.upsert_events([surv(ENTRY_AT)])
    assert s3(store)[0].strength == 0.7


def test_gsm_exit_long_is_off_by_default(store):
    add_prices(store, path((60, 100, 100)), start=date(2024, 1, 1))
    store.upsert_events([surv(ist(2024, 1, 5, 19, 0), list_name="gsm"),
                         surv(ist(2024, 3, 22, 19, 0), list_name="gsm", action="exit",
                              effective="2024-03-25")])
    kinds = {o.kind for o in s3(store, start=date(2024, 3, 1), end=date(2024, 3, 31))}
    assert SignalKind.LONG_ENTRY not in kinds


def test_gsm_exit_long_behind_flag(store):
    add_prices(store, path((60, 100, 100)), start=date(2024, 1, 1))
    store.upsert_events([surv(ist(2024, 1, 5, 19, 0), list_name="gsm"),
                         surv(ist(2024, 3, 22, 19, 0), list_name="gsm", action="exit",
                              effective="2024-03-25")])
    out = s3(store, start=date(2024, 3, 1), end=date(2024, 3, 31),
             params={"s3": {"gsm_exit_long": True}})
    longs = [o for o in out if o.kind is SignalKind.LONG_ENTRY]
    assert len(longs) == 1
    assert longs[0].strength == 0.2 and longs[0].hold_days == 20
    assert longs[0].isin == ISIN


def test_gsm_exit_long_skipped_while_on_another_list(store):
    add_prices(store, path((60, 100, 100)), start=date(2024, 1, 1))
    store.upsert_events([surv(ist(2024, 1, 5, 19, 0), list_name="gsm"),
                         surv(ist(2024, 3, 1, 19, 0), list_name="asm_lt"),
                         surv(ist(2024, 3, 22, 19, 0), list_name="gsm", action="exit",
                              effective="2024-03-25")])
    out = s3(store, start=date(2024, 3, 1), end=date(2024, 3, 31),
             params={"s3": {"gsm_exit_long": True}})
    assert all(o.kind is SignalKind.VETO for o in out)


def test_downward_stage_change_neither_starts_nor_ends_a_veto(store):
    entry = surv(ENTRY_AT, list_name="asm_lt", stage="IV")
    down = surv(ist(2024, 3, 13, 19, 0), list_name="asm_lt", action="stage_change",
                effective="2024-03-14", stage="I", prev_stage="IV", stage_direction="down")
    store.upsert_events([entry, down])
    out = s3(store)
    assert out and all(o.event_ids == [entry.event_id] for o in out)  # chain from the entry only
    assert out[-1].as_of > ist(2024, 3, 14)  # still renewing after the lighter stage


def test_upward_stage_change_starts_a_fresh_veto(store):
    up = surv(ist(2024, 3, 13, 19, 0), list_name="asm_lt", action="stage_change",
              effective="2024-03-14", stage="IV", prev_stage="I", stage_direction="up")
    store.upsert_events([up])
    out = s3(store)
    assert out and out[0].as_of == ist(2024, 3, 13, 19, 0)


def test_source_switch_changes_are_ignored(store):
    store.upsert_events([surv(ENTRY_AT, source_switch=True)])
    assert s3(store) == []
