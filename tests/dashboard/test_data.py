import json
import subprocess
import sys
from datetime import date

import pandas as pd
import pytest

from alphaprint.backtest.paper import paper_step
from alphaprint.core.store import Store
from alphaprint.core.timeutil import ist
from alphaprint.dashboard import data
from tests.backtest.conftest import add_stock, config, sig, weekdays

DAYS = weekdays(date(2026, 1, 1), date(2026, 3, 6))


@pytest.fixture
def work(tmp_path):
    path = tmp_path / "daily.duckdb"
    with Store(path) as st:
        add_stock(st, "AAA", days=DAYS)
        st.write_signals([sig("S1", "long_entry", ist(2026, 2, 16, 20), "AAA", hold_days=10),
                          sig("S3", "veto", ist(2026, 2, 16, 20), "BBB")],
                         run_id="daily-20260216")
        cfg = config(liquidate_at_end=False)
        paper_step(st, date(2026, 2, 16), signals_run="daily-20260216", config=cfg)
        paper_step(st, date(2026, 2, 20), signals_run="daily-20260216", config=cfg)
    return path


def test_missing_store_is_reported_not_raised_as_crash(tmp_path):
    with pytest.raises(data.StoreBusy):
        data.paper(tmp_path / "nope.duckdb")


def test_locked_store_is_reported(work):
    with Store(work), pytest.raises(data.StoreBusy):  # a writer in this process
        data.paper(work)


def test_store_locked_by_another_process_is_reported(work):
    # the evening run is a separate process holding the write lock
    code = (f"import duckdb, time; c = duckdb.connect({str(work)!r}); "
            "print('locked', flush=True); time.sleep(30)")
    holder = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "locked"
        with pytest.raises(data.StoreBusy):
            data.paper(work)
    finally:
        holder.kill()
        holder.wait()


def test_store_without_ledger_is_not_started(tmp_path):
    path = tmp_path / "empty.duckdb"
    Store(path).close()
    assert not data.paper(path).started
    assert data.accounts(path) == []


def test_paper_book_after_steps(work):
    p = data.paper(work)
    assert p.started and data.accounts(work) == ["default"]
    assert list(p.positions["symbol"]) == ["AAA"]
    assert p.cash["trade_date"].is_monotonic_increasing
    assert p.cash["trade_date"].is_unique
    assert set(p.fills["side"]) == {"buy"}
    assert isinstance(p.positions["entry_date"].iloc[0], date)  # plain dates for display


def test_latest_signals_are_the_newest_daily_run_and_day(work):
    run, df = data.latest_signals(work)
    assert run == "daily-20260216"
    assert list(df["kind"]) == ["long_entry", "veto"]  # entries first


def test_backtest_snapshot_missing_and_present(tmp_path):
    assert data.backtest(tmp_path) is None
    pd.DataFrame({"strategy": [1.0, 1.1]}).to_parquet(tmp_path / "equity.parquet")
    for name in ("yearly", "attribution", "trades"):
        pd.DataFrame({"x": [1]}).to_parquet(tmp_path / f"{name}.parquet")
    (tmp_path / "meta.json").write_text(json.dumps({"run_id": "r", "metrics": {}}))
    assert data.backtest(tmp_path).meta["run_id"] == "r"


def test_daily_reports_and_runs(tmp_path):
    (tmp_path / "2026-12-28.md").write_text("# x")
    (tmp_path / "notes.md").write_text("# not a daily report")
    (tmp_path / "runs.jsonl").write_text('{"day": "2026-12-25"}\n{"day": "2026-12-28"}\n')
    assert [p.stem for p in data.daily_reports(tmp_path)] == ["2026-12-28"]
    assert list(data.runs(tmp_path / "runs.jsonl")["day"]) == ["2026-12-28", "2026-12-25"]
