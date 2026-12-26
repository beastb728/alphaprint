from pathlib import Path

import pytest
from typer.testing import CliRunner

from alphaprint.cli import app
from alphaprint.core.store import Store
from tests.signals import scenario

FIXTURES = Path(__file__).parents[1] / "fixtures" / "signals"
runner = CliRunner()


@pytest.fixture
def store_path(tmp_path):
    path = tmp_path / "signals.duckdb"
    with Store(path) as s:
        scenario.build(s)
    return path


def invoke(*args):
    return runner.invoke(app, ["signals", *args])


def rows(path, run_id):
    with Store(path, read_only=True) as s:
        return s.signals(run_id=run_id)


def test_run_writes_signals_and_prints_monthly_counts(store_path):
    res = invoke("run", "--start", "2024-03-01", "--end", "2024-03-31",
                 "--store", str(store_path), "--run-id", "t1")
    assert res.exit_code == 0, res.output
    assert "run t1" in res.output
    assert "2024-03" in res.output and "total" in res.output
    assert "S1 long_entry" in res.output
    df = rows(store_path, "t1")
    assert set(df["signal_code"]) == {"S1", "S2", "S3", "S4", "S5", "S6"}  # S9 off by default
    assert all(isinstance(ids, list) and ids for ids in df["event_ids"])


def test_run_id_reuse_needs_replace(store_path):
    args = ["run", "--start", "2024-03-01", "--end", "2024-03-31", "--store", str(store_path),
            "--run-id", "t2"]
    assert invoke(*args).exit_code == 0
    n = len(rows(store_path, "t2"))
    assert invoke(*args).exit_code != 0
    assert invoke(*args, "--replace").exit_code == 0
    assert len(rows(store_path, "t2")) == n


def test_dry_run_writes_nothing(store_path):
    res = invoke("run", "--start", "2024-03-01", "--end", "2024-03-31", "--store",
                 str(store_path), "--run-id", "dry", "--dry-run")
    assert res.exit_code == 0, res.output
    assert rows(store_path, "dry").empty


def test_codes_and_params_file(store_path):
    res = invoke("run", "--start", "2024-03-01", "--end", "2024-03-31", "--store",
                 str(store_path), "--run-id", "p", "--codes", "S1,S9",
                 "--params", str(FIXTURES / "params_override.json"))
    assert res.exit_code == 0, res.output
    df = rows(store_path, "p")
    assert set(df["signal_code"]) == {"S1", "S9"}
    assert set(df.loc[df["signal_code"] == "S1", "hold_days"]) == {30}


def test_list_and_params_commands():
    res = invoke("list")
    assert res.exit_code == 0 and "S4" in res.output
    res = invoke("params", "--params", str(FIXTURES / "params_override.json"))
    assert res.exit_code == 0 and '"hold_days": 30' in res.output


def test_end_before_start_is_rejected(store_path):
    res = invoke("run", "--start", "2024-03-31", "--end", "2024-03-01", "--store",
                 str(store_path))
    assert res.exit_code != 0
