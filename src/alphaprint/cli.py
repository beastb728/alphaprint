"""Command line entry point: `uv run alphaprint --help`.

Each workstream owns `alphaprint/<workstream>/cli.py` exposing a Typer `app`; it is mounted here as a
sub-command when it exists, so workstreams never need to edit this file.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import typer

from alphaprint.core import config
from alphaprint.core.store import Store

app = typer.Typer(no_args_is_help=True, help="Alphaprint: a smart-money trading algorithm")

for _name in ("engine", "signals", "backtest", "crypto", "daily", "dashboard"):
    try:
        _mod = importlib.import_module(f"alphaprint.{_name}.cli")
    except ModuleNotFoundError as exc:
        if exc.name != f"alphaprint.{_name}.cli":
            raise
        continue
    app.add_typer(_mod.app, name=_name)


@app.command()
def init(store: Path = typer.Option(None, help="Store path (default: data/store.duckdb)")) -> None:
    """Create the store and its tables."""
    with Store(store) as s:
        typer.echo(f"store ready at {s.path}")


@app.command()
def info(store: Path = typer.Option(None)) -> None:
    """Row counts per table."""
    with Store(store or config.STORE_PATH, read_only=True) as s:
        for table, n in s.counts().items():
            typer.echo(f"{table:20} {n:>12,}")


@app.command()
def snapshot(dest: Path, store: Path = typer.Option(None)) -> None:
    """Copy a store (read-only: the source file is never modified). Run it between collector
    runs: DuckDB refuses to open a file another process is writing."""
    with Store(store or config.STORE_PATH, read_only=True) as s:
        typer.echo(f"copied to {s.snapshot(dest)}")


@app.command()
def merge(
    sources: list[Path] = typer.Argument(None, help="Dev stores (default: data/dev/*.duckdb)"),
    into: Path = typer.Option(None, help="Target store (default: data/store.duckdb)"),
) -> None:
    """Merge workstream dev stores into one store. Sources are opened read-only; a store a
    collector is writing is skipped and reported."""
    from alphaprint.core.merge import merge_stores

    target = into or config.STORE_PATH
    srcs = sources or sorted((config.DATA_DIR / "dev").glob("*.duckdb"))
    report = merge_stores(target, srcs)
    for name in report.merged:
        tables = ", ".join(f"{t} {n:,}" for t, n in report.rows[name].items())
        typer.echo(f"merged  {name}: {tables}")
    for name, why in report.skipped.items():
        typer.echo(f"skipped {name}: {why}")
    for c in report.conflicts:
        typer.echo(f"conflict {c}")
    with Store(target, read_only=True) as s:
        typer.echo(f"target {target}: " + ", ".join(f"{t} {n:,}" for t, n in s.counts().items()))
