"""Cross-signal contract tests: point in time, determinism, registry, parameters."""

from datetime import date, timedelta

import pandas as pd
import pytest

from alphaprint.core.models import SignalKind, SignalOutput
from alphaprint.core.timeutil import ist
from alphaprint.signals.base import PitViolation, RunContext, make_output
from alphaprint.signals.params import SignalParams
from alphaprint.signals.registry import REGISTRY, build, monthly_counts, run_signals
from tests.signals import scenario

FAR_FUTURE = ist(2100, 1, 1)


# The contract covers every registered signal, including those off by default.
ALL = list(REGISTRY)

def key(o: SignalOutput):
    return (o.signal_code, o.kind.value, o.as_of, o.isin, o.symbol, o.strength, o.hold_days,
            o.expires_at, o.reason, tuple(o.event_ids))


@pytest.fixture
def full(store):
    scenario.build(store)
    return store


def test_every_signal_fires_in_the_scenario(full):
    out = run_signals(full, scenario.START, scenario.END, codes=ALL)
    assert {o.signal_code for o in out} == set(REGISTRY)


def test_as_of_is_never_before_first_public_at(full):
    out = run_signals(full, scenario.START, scenario.END, codes=ALL)
    events = full.events(as_of=FAR_FUTURE).set_index("event_id")
    for o in out:
        assert o.event_ids, f"{o.signal_code} cites no events"
        for eid in o.event_ids:
            assert o.as_of >= events.loc[eid, "first_public_at"], (o.signal_code, eid)


def test_outputs_are_inside_the_run_and_well_formed(full):
    s, e = ist(2024, 3, 1), ist(2024, 3, 31, 23, 59, 59)
    for o in run_signals(full, scenario.START, scenario.END, codes=ALL):
        assert s <= o.as_of <= e
        assert 0.0 <= o.strength <= 1.0
        if o.kind is SignalKind.LONG_ENTRY:
            assert o.hold_days and o.expires_at is None
        if o.kind is SignalKind.VETO:
            assert o.expires_at is not None and o.expires_at > o.as_of


def test_events_public_after_the_run_change_nothing(store, tmp_path):
    scenario.build(store)
    clean = [key(o) for o in run_signals(store, scenario.START, scenario.END, codes=ALL)]
    store.upsert_events(scenario.late_events())
    with_late = [key(o) for o in run_signals(store, scenario.START, scenario.END, codes=ALL)]
    assert with_late == clean


def test_late_events_are_used_once_public(store):
    scenario.build(store, with_late=True)
    april = run_signals(store, date(2024, 4, 1), date(2024, 4, 30), codes=ALL)
    assert any(o.signal_code == "S5" for o in april)  # the April-public default


def test_store_reads_never_look_past_the_run_end(full, monkeypatch):
    seen = []
    real = full.events

    def spy(as_of, *args, **kwargs):
        seen.append(as_of)
        return real(as_of, *args, **kwargs)

    monkeypatch.setattr(full, "events", spy)
    run_signals(full, scenario.START, scenario.END, codes=ALL)
    assert seen and max(seen) <= ist(2024, 3, 31, 23, 59, 59)


def test_runs_are_deterministic(full):
    a = [key(o) for o in run_signals(full, scenario.START, scenario.END, codes=ALL)]
    b = [key(o) for o in run_signals(full, scenario.START, scenario.END, codes=ALL)]
    assert a == b


def test_splitting_the_range_gives_the_same_vetoes(full):
    whole = [key(o) for o in run_signals(full, scenario.START, scenario.END,
                                         codes=["S3", "S4", "S5", "S6", "S9"])]
    halves = [key(o) for o in run_signals(full, date(2024, 3, 1), date(2024, 3, 15),
                                          codes=["S3", "S4", "S5", "S6", "S9"])]
    halves += [key(o) for o in run_signals(full, date(2024, 3, 16), date(2024, 3, 31),
                                           codes=["S3", "S4", "S5", "S6", "S9"])]
    assert sorted(halves, key=str) == sorted(whole, key=str)


def test_make_output_rejects_citing_a_future_event(full):
    ctx = RunContext.for_dates(full, scenario.START, scenario.END)
    used = pd.DataFrame({"event_id": ["x"], "fpa": [ist(2024, 3, 10, 19, 0)]})
    with pytest.raises(PitViolation):
        make_output(code="S1", kind="long_entry", as_of=ist(2024, 3, 10, 18, 0), reason="r",
                    key="INE000A01011", ctx=ctx, used=used, hold_days=40)


def test_registry_rejects_unknown_codes_and_subsets(full):
    with pytest.raises(KeyError):
        build(["S99"])
    out = run_signals(full, scenario.START, scenario.END, codes=["s9", " S5 "])
    assert {o.signal_code for o in out} == {"S5", "S9"}


def test_registry_refuses_outputs_outside_the_run(full, monkeypatch):
    class Leaky:
        code, name = "S9", "leaky"

        def run(self, ctx):
            return [SignalOutput("S9", "veto", ctx.end + timedelta(days=1), "late",
                                 isin="INE000A01011")]

    monkeypatch.setitem(REGISTRY, "S9", Leaky)
    with pytest.raises(PitViolation):
        run_signals(full, scenario.START, scenario.END, codes=["S9"])


def test_monthly_counts(full):
    out = run_signals(full, date(2024, 2, 1), scenario.END)
    table = monthly_counts(out)
    assert list(table.index) == ["2024-03", "total"]
    assert table.loc["total"].sum() == len(out)
    assert "S1 long_entry" in table.columns
    assert monthly_counts([]).empty


def test_params_overrides():
    p = SignalParams.from_dict({"s1": {"hold_days": 30, "categories": ["promoter"]},
                                "s3": {"max_days": {"asm_st": 10}}})
    assert p.s1.hold_days == 30
    assert p.s1.categories == ("promoter",)
    assert p.s3.max_days == {"asm_st": 10}
    assert p.s2 == SignalParams().s2
    assert SignalParams.from_dict(p.to_dict()) == p
    with pytest.raises(KeyError):
        SignalParams.from_dict({"s7": {}})
    with pytest.raises(KeyError):
        SignalParams.from_dict({"s1": {"hold": 30}})


def test_naive_run_bounds_are_rejected(full):
    from datetime import datetime

    from alphaprint.core.timeutil import NaiveDatetimeError

    with pytest.raises(NaiveDatetimeError):
        RunContext(store=full, start=datetime(2024, 3, 1), end=datetime(2024, 3, 31))


def test_calendar_fills_data_holes_but_keeps_holidays():
    from alphaprint.signals.base import fill_calendar_gaps
    from tests.signals.helpers import weekdays

    jan = [d for d in weekdays(date(2024, 1, 1), 10) if d != date(2024, 1, 3)]  # one holiday
    jul = weekdays(date(2024, 7, 1), 5)
    filled = fill_calendar_gaps(jan + jul)
    assert date(2024, 1, 3) not in filled  # a one-day closure stays closed
    assert date(2024, 3, 15) in filled  # months of missing bars become weekdays
    assert filled == sorted(set(filled))


def test_s9_off_by_default_but_runs_on_request():
    from alphaprint.signals.registry import DEFAULT_CODES, build

    assert "S9" not in DEFAULT_CODES
    assert "S9" not in [sig.code for sig in build()]
    assert [sig.code for sig in build(["S9"])] == ["S9"]
