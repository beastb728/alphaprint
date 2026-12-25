"""CLI wiring: commands run against a temp store and temp raw folder, never the network."""

from typer.testing import CliRunner

from alphaprint.core.store import Store
from alphaprint.engine.filings.cli import app
from tests.engine.filings.conftest import fx

runner = CliRunner()


def test_help_lists_commands():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    for cmd in ("backfill", "daily", "reparse", "refdata", "pdfs", "status"):
        assert cmd in result.output


def test_reparse_rebuilds_events_from_raw_files(tmp_path, tmp_raw):
    raw = tmp_raw / "nse_sast31" / "2026" / "12" / "25"
    raw.mkdir(parents=True)
    (raw / "equities_20200101_20200131.json").write_bytes(fx("nse_sast31.json"))
    store = tmp_path / "cli.duckdb"
    result = runner.invoke(app, ["reparse", "-s", "nse_sast31", "--store", str(store)])
    assert result.exit_code == 0, result.output
    assert "nse_sast31" in result.output
    with Store(store, read_only=True) as s:
        assert s.con.execute("SELECT count(*) FROM events WHERE event_type = 'pledge'"
                             ).fetchone()[0] == 5
    status = runner.invoke(app, ["status", "--store", str(store)])
    assert status.exit_code == 0 and "pledge" in status.output


def test_backfill_rejects_unknown_source(tmp_path):
    result = runner.invoke(app, ["backfill", "-s", "nope", "--store", str(tmp_path / "x.duckdb")])
    assert result.exit_code != 0
