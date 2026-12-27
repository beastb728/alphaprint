"""`alphaprint dashboard run` starts the local dashboard; `snapshot` saves a backtest for it."""

from __future__ import annotations

import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

import typer

from alphaprint.dashboard.snapshot import DEFAULT_DIR, save_backtest

app = typer.Typer(no_args_is_help=True, help="Local dashboard (paper account, signals, backtest)")


@app.command()
def run(port: int = typer.Option(8501, help="Port on localhost"),
        open_browser: bool = typer.Option(True, "--open/--no-open",
                                          help="Open a browser tab")) -> None:
    """Start the dashboard at http://localhost:PORT (only this computer can reach it)."""
    app_py = Path(__file__).with_name("app.py")
    cmd = [sys.executable, "-m", "streamlit", "run", str(app_py),
           "--server.address", "127.0.0.1", "--server.port", str(port),
           "--server.headless", "false" if open_browser else "true",
           "--browser.gatherUsageStats", "false", "--theme.base", "light",
           "--client.toolbarMode", "minimal"]
    raise typer.Exit(subprocess.call(cmd))


@app.command()
def snapshot(store: Path = typer.Option(..., help="Store with prices, events and the signals run"),
             signals_run: str = typer.Option(..., help="run_id in the signals table"),
             start: datetime = typer.Option("2020-01-01", formats=["%Y-%m-%d"]),
             end: datetime = typer.Option(None, formats=["%Y-%m-%d"],
                                          help="Last trading day (default: today)"),
             out: Path = typer.Option(DEFAULT_DIR, help="Output folder")) -> None:
    """Run the backtest once and save its curve, years and trades for the dashboard."""
    e = end.date() if end else date.today()
    path = save_backtest(store, signals_run, start.date(), e, out)
    typer.echo(f"saved {path}")
