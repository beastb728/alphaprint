from datetime import date

import pandas as pd
from typer.testing import CliRunner

from alphaprint.backtest.cli import app
from alphaprint.core.store import Store
from alphaprint.core.timeutil import ist

from .conftest import add_stock, isin_for, sig

runner = CliRunner()


def build_store(path):
    with Store(path) as s:
        for i, sym in enumerate(["AAA", "BBB", "CCC", "DDD", "EEE"]):
            add_stock(s, sym, base=100.0 + 5 * i, drift=0.0015 * (i - 1))
        s.write_signals([
            sig("S1", "long_entry", ist(2026, 2, 16, 21), "AAA", hold_days=10),
            sig("S1", "long_entry", ist(2026, 3, 2, 21), "DDD", hold_days=10),
            sig("S2", "long_entry", ist(2026, 2, 20, 8), "EEE", hold_days=15),
            sig("S3", "veto", ist(2026, 3, 4, 19), "DDD", expires_at=ist(2026, 3, 20, 15, 30)),
        ], run_id="r1")
    return path


def test_run_writes_report_and_chart(tmp_path):
    path = build_store(tmp_path / "cli.duckdb")
    out = tmp_path / "reports"
    res = runner.invoke(app, ["run", "--start", "2026-02-02", "--end", "2026-04-30",
                              "--signals-run", "r1", "--store", str(path),
                              "--out-dir", str(out)])
    assert res.exit_code == 0, res.output
    md = out / "backtest_r1_2026-02-02_2026-04-30.md"
    png = out / "backtest_r1_2026-02-02_2026-04-30.png"
    assert md.exists() and png.exists() and png.stat().st_size > 10_000
    text = md.read_text()
    for heading in ("## Summary", "## Benchmarks", "## Per-signal attribution",
                    "## Tax by financial year", "## Parameters"):
        assert heading in text
    assert "veto" in text  # DDD's exit reason
    assert "CAGR" in res.output


def test_event_study_from_signals(tmp_path):
    path = build_store(tmp_path / "cli.duckdb")
    out = tmp_path / "reports"
    res = runner.invoke(app, ["event-study", "--store", str(path), "--signals-run", "r1",
                              "--horizons", "1,5,20", "--out-dir", str(out),
                              "--title", "smoke"])
    assert res.exit_code == 0, res.output
    assert (out / "event_study_smoke.md").exists()
    events = pd.read_csv(out / "event_study_smoke_events.csv")
    assert len(events) == 3
    assert set(events["isin"]) == {isin_for(s) for s in ("AAA", "DDD", "EEE")}


def test_event_study_from_csv(tmp_path):
    path = build_store(tmp_path / "cli.duckdb")
    csv = tmp_path / "events.csv"
    pd.DataFrame([{"symbol": "BBB", "ts": "2026-02-18T20:00:00+05:30"}]).to_csv(csv,
                                                                               index=False)
    res = runner.invoke(app, ["event-study", "--store", str(path), "--csv", str(csv),
                              "--out-dir", str(tmp_path)])
    assert res.exit_code == 0, res.output
    assert "+1" in res.output


def test_paper_step_twice(tmp_path):
    path = build_store(tmp_path / "cli.duckdb")
    args = ["paper-step", "--date", "2026-02-18", "--store", str(path)]
    first = runner.invoke(app, args)
    assert first.exit_code == 0, first.output
    assert "processed" in first.output
    second = runner.invoke(app, args)
    assert second.exit_code == 0, second.output
    assert "already recorded" in second.output
    with Store(path, read_only=True) as s:
        steps = s.con.execute("SELECT count(*) FROM bt_paper_steps").fetchall()[0][0]
        assert steps == 1
    show = runner.invoke(app, ["paper-show", "--store", str(path)])
    assert show.exit_code == 0, show.output
    assert date(2026, 2, 18).isoformat() in show.output
