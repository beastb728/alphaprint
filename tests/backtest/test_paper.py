from datetime import date

import pandas as pd
import pytest

from alphaprint.backtest.paper import ledger_tables, paper_step
from alphaprint.core.timeutil import ist

from .conftest import add_stock, config, sig, weekdays

DAYS = weekdays(date(2026, 1, 1), date(2026, 3, 6))


@pytest.fixture
def ledger(store):
    for s in ("AAA", "BBB"):
        add_stock(store, s, days=DAYS)
    store.write_signals([
        sig("S1", "long_entry", ist(2026, 2, 16, 20), "AAA", hold_days=3),
        sig("S1", "long_entry", ist(2026, 2, 19, 8, 0), "BBB", hold_days=2),
    ], run_id="r1")
    return store


def cfg():
    return config(liquidate_at_end=False)


def snapshot(store):
    t = ledger_tables(store)
    return {k: v.drop(columns=[c for c in ("window_start", "window_end") if c in v.columns])
            for k, v in t.items()}


def test_signal_fills_at_next_open_on_the_following_step(ledger):
    r1 = paper_step(ledger, date(2026, 2, 16), config=cfg())
    assert r1.new_orders == 1 and r1.pending == 1 and r1.fills.empty
    # Tuesday 17 Feb is a holiday in this market; the order waits.
    r2 = paper_step(ledger, date(2026, 2, 18), config=cfg())
    assert r2.processed_days == [date(2026, 2, 18)]
    assert r2.fills["symbol"].tolist() == ["AAA"]
    assert r2.fills["trade_date"].tolist() == [pd.Timestamp("2026-02-18")]
    assert len(r2.positions) == 1


def test_running_a_step_twice_changes_nothing(ledger):
    paper_step(ledger, date(2026, 2, 16), config=cfg())
    paper_step(ledger, date(2026, 2, 18), config=cfg())
    before = snapshot(ledger)
    again = paper_step(ledger, date(2026, 2, 18), config=cfg())
    assert again.already_applied
    after = snapshot(ledger)
    for name in before:
        pd.testing.assert_frame_equal(before[name], after[name])


def test_forced_rerun_is_deterministic(ledger):
    paper_step(ledger, date(2026, 2, 16), config=cfg())
    paper_step(ledger, date(2026, 2, 20), config=cfg())
    before = snapshot(ledger)
    redo = paper_step(ledger, date(2026, 2, 20), config=cfg(), force=True)
    assert not redo.already_applied
    after = snapshot(ledger)
    for name in before:
        pd.testing.assert_frame_equal(before[name], after[name])


def test_steps_must_run_in_order(ledger):
    paper_step(ledger, date(2026, 2, 20), config=cfg())
    with pytest.raises(ValueError, match="date order"):
        paper_step(ledger, date(2026, 2, 18), config=cfg())


def test_skipped_days_are_caught_up_and_hold_exits_happen(ledger):
    paper_step(ledger, date(2026, 2, 16), config=cfg())
    res = paper_step(ledger, date(2026, 2, 27), config=cfg())
    assert res.processed_days[0] == date(2026, 2, 18)
    assert res.processed_days[-1] == date(2026, 2, 27)
    f = res.fills.sort_values(["trade_date", "side"])
    # AAA: in 18 Feb, out 3 days later (23 Feb). BBB: pre-open signal on 19 Feb fills that
    # day, out 2 days later (23 Feb).
    got = {(r.symbol, r.side): r.trade_date.date() for r in f.itertuples()}
    assert got == {("AAA", "buy"): date(2026, 2, 18), ("AAA", "sell"): date(2026, 2, 23),
                   ("BBB", "buy"): date(2026, 2, 19), ("BBB", "sell"): date(2026, 2, 23)}
    assert res.positions.empty
    t = ledger_tables(ledger)
    cash = t["bt_paper_cash"]
    step_rows = cash[cash["step_date"] == pd.Timestamp("2026-02-27")]
    assert len(step_rows) == len(res.processed_days)
    assert cash["trade_date"].is_unique
    assert cash["equity"].iloc[-1] == pytest.approx(res.equity)


def test_orders_wait_when_prices_are_not_loaded_yet(ledger):
    ledger.write_signals([sig("S1", "long_entry", ist(2026, 3, 6, 20), "AAA", hold_days=3)],
                         run_id="r1")
    paper_step(ledger, date(2026, 3, 5), config=cfg())
    res = paper_step(ledger, date(2026, 3, 9), config=cfg())  # prices end 6 March
    assert res.pending == 1
    assert any("prices loaded through" in w for w in res.warnings)
    orders = ledger_tables(ledger)["bt_paper_orders"]
    assert orders["fill_date"].max() == pd.Timestamp("2026-03-09")


def test_accounts_are_separate(ledger):
    paper_step(ledger, date(2026, 2, 20), account="a", config=cfg())
    paper_step(ledger, date(2026, 2, 20), account="b", config=config(initial_capital=5e5,
                                                                      liquidate_at_end=False))
    a, b = ledger_tables(ledger, "a"), ledger_tables(ledger, "b")
    assert a["bt_paper_steps"]["equity"].iloc[0] != b["bt_paper_steps"]["equity"].iloc[0]
