import math
from datetime import date

import numpy as np
import pandas as pd
import pytest

from alphaprint.backtest.event_study import clustered_mean, event_study
from alphaprint.core.timeutil import ist

from .conftest import DAYS, add_stock, isin_for

N_STOCKS = 20


def _flat(jump_day=None, jump=0.10):
    """Flat at 100; from `jump_day` on, everything is `jump` higher (the gap is at its open)."""
    def fn(i, d):
        px = 100.0 * (1 + jump) if jump_day is not None and d >= jump_day else 100.0
        return px, px
    return fn


def test_clustered_mean_matches_formula():
    x = np.array([0.01, 0.03, -0.02, 0.05, 0.00, 0.02])
    c = ["d1", "d1", "d2", "d2", "d3", "d3"]
    res = clustered_mean(x, c)
    e = x - x.mean()
    sums = np.array([e[0] + e[1], e[2] + e[3], e[4] + e[5]])
    var = 3 / 2 * (sums ** 2).sum() / 36
    assert res["mean"] == pytest.approx(x.mean())
    assert res["se"] == pytest.approx(math.sqrt(var))
    assert res["clusters"] == 3 and res["n"] == 6


def test_clustering_widens_se_for_same_day_events():
    rng = np.random.default_rng(0)
    day_shock = rng.normal(0, 0.05, 10)
    x = np.repeat(day_shock, 10) + rng.normal(0, 0.005, 100)
    clusters = np.repeat(np.arange(10), 10)
    clustered = clustered_mean(x, clusters)["se"]
    iid = x.std(ddof=1) / math.sqrt(len(x))
    assert clustered > 2 * iid


@pytest.fixture
def jumps(store):
    """20 flat stocks; stocks J0..J4 gap up 10% at the open after their event's next open."""
    events = []
    for k in range(N_STOCKS):
        sym = f"S{k:02d}"
        if k < 5:
            # Event public in the evening of day 40+k; entry at the next open (day 41+k);
            # the gap comes one day later (day 42+k), so a follower can catch it.
            ev_day = DAYS[40 + 2 * k]
            add_stock(store, sym, price_fn=_flat(DAYS[42 + 2 * k]))
            events.append({"isin": isin_for(sym), "ts": ist(ev_day.year, ev_day.month,
                                                            ev_day.day, 20, 0),
                           "group": "catchable"})
        elif k < 8:
            # Here the gap is at the entry open itself: already priced in for a follower.
            ev_day = DAYS[40 + 2 * k]
            add_stock(store, sym, price_fn=_flat(DAYS[41 + 2 * k]))
            events.append({"isin": isin_for(sym), "ts": ist(ev_day.year, ev_day.month,
                                                            ev_day.day, 20, 0),
                           "group": "priced_in"})
        else:
            add_stock(store, sym, price_fn=_flat())
    return store, pd.DataFrame(events)


def test_event_study_captures_drift_after_next_open(jumps):
    store, events = jumps
    res = event_study(store, events, horizons=(1, 5, 20))
    s = res.summary.set_index(["group", "horizon"])
    # Each catchable stock gains 10% at the open after its entry; only one stock jumps on
    # any day, so the universe gains 10% / 20 that day.
    expected = 0.10 - 0.10 / N_STOCKS
    assert s.loc[("catchable", 1), "mean_ar"] == pytest.approx(expected, rel=1e-6)
    assert s.loc[("catchable", 5), "mean_raw"] == pytest.approx(0.10)
    # Over 5 days other stocks' jumps lift the benchmark too: AR = R - B per event.
    ev = res.events
    for h in (1, 5, 20):
        assert (ev[f"ar_{h}"] - (ev[f"r_{h}"] - ev[f"b_{h}"])).abs().max() < 1e-12
    # Gaps at the entry open are not captured (no look-ahead).
    assert s.loc[("priced_in", 5), "mean_raw"] == pytest.approx(0.0, abs=1e-12)
    assert s.loc[("priced_in", 1), "mean_ar"] == pytest.approx(0.0, abs=1e-12)
    assert s.loc[("all", 1), "n"] == 8 and s.loc[("all", 1), "dates"] == 8
    assert s.loc[("catchable", 1), "mean_ar_net"] < s.loc[("catchable", 1), "mean_ar"]
    ev = res.events.set_index("isin")
    first = ev.loc[isin_for("S00")]
    assert first["t0"] == DAYS[41]


def test_event_without_bar_on_entry_day_is_dropped(store):
    for k in range(3):
        add_stock(store, f"S{k:02d}", price_fn=_flat())
    late = [d for d in DAYS if d >= date(2026, 3, 2)]
    add_stock(store, "LATE", days=late, price_fn=_flat())
    events = pd.DataFrame([
        {"isin": isin_for("LATE"), "ts": ist(2026, 2, 18, 20)},
        {"isin": isin_for("S00"), "ts": ist(2026, 2, 18, 20)},
        {"isin": "INE999Z99999", "ts": ist(2026, 2, 18, 20)},
    ])
    res = event_study(store, events, horizons=(1, 5))
    assert len(res.events) == 1
    reasons = sorted(res.dropped["reason"])
    assert reasons == ["no bar on entry day", "no prices for security"]


def test_horizon_past_data_is_left_out(store):
    for k in range(3):
        add_stock(store, f"S{k:02d}", price_fn=_flat())
    last = DAYS[-3]
    events = pd.DataFrame([{"isin": isin_for("S00"),
                            "ts": ist(last.year, last.month, last.day, 20)}])
    res = event_study(store, events, horizons=(1, 5))
    row = res.events.iloc[0]
    assert not math.isnan(row["ar_1"]) and math.isnan(row["ar_5"])
    assert list(res.summary["horizon"]) == [1]
