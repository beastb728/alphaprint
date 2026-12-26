"""`uv run alphaprint signals ...`: run the India Tier 1 signals and write them to the signals table."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import typer

from alphaprint.core import config
from alphaprint.core.store import Store
from alphaprint.signals.params import SignalParams
from alphaprint.signals.registry import DEFAULT_CODES, REGISTRY, monthly_counts, run_signals

app = typer.Typer(no_args_is_help=True, help="India Tier 1 signals (S1-S6, S9)")

DATE = ["%Y-%m-%d"]


def _load_params(path: Path | None) -> SignalParams:
    if path is None:
        return SignalParams()
    return SignalParams.from_dict(json.loads(path.read_text()))


@app.command()
def run(
    start: datetime = typer.Option(..., formats=DATE, help="First as_of date (IST), YYYY-MM-DD"),
    end: datetime = typer.Option(..., formats=DATE, help="Last as_of date (IST), YYYY-MM-DD"),
    store: Path = typer.Option(None, help="Store file (default: $ALPHAPRINT_STORE or data/store.duckdb)"),
    run_id: str = typer.Option(None, "--run-id", help="Label for this run (default: timestamp)"),
    codes: str = typer.Option("", help="Comma-separated signal codes (default: all but S9)"),
    params: Path = typer.Option(None, help="JSON file of parameter overrides"),
    replace: bool = typer.Option(False, help="Delete earlier rows with the same run id first"),
    dry_run: bool = typer.Option(False, help="Compute and print counts without writing"),
) -> None:
    """Compute signals with as_of in [start, end], write them, print counts per month."""
    if end < start:
        raise typer.BadParameter("--end is before --start")
    run_id = run_id or datetime.now(config.IST).strftime("sig-%Y%m%d-%H%M%S")
    chosen = [c for c in codes.split(",") if c.strip()] or None
    with Store(store or config.STORE_PATH, read_only=dry_run) as s:
        if not dry_run and not s.signals(run_id=run_id).empty:
            if not replace:
                raise typer.BadParameter(f"run id {run_id!r} already has rows; pass --replace")
            s.con.execute("DELETE FROM signals WHERE run_id = ?", [run_id])
        outputs = run_signals(s, start.date(), end.date(), codes=chosen,
                              params=_load_params(params))
        written = 0 if dry_run else s.write_signals(outputs, run_id)
        typer.echo(f"store {s.path} | run {run_id} | {len(outputs)} signals"
                   f"{'' if dry_run else f', {written} written'}")
    table = monthly_counts(outputs)
    typer.echo("no signals in range" if table.empty else table.to_string())


@app.command("list")
def list_signals() -> None:
    """Registered signals."""
    for code, factory in REGISTRY.items():
        off = "" if code in DEFAULT_CODES else "  (off by default)"
        typer.echo(f"{code:4} {factory.name}{off}")


@app.command("params")
def show_params(params: Path = typer.Option(None, help="JSON overrides to apply")) -> None:
    """Print the effective parameters as JSON."""
    typer.echo(json.dumps(_load_params(params).to_dict(), indent=2, default=str))
