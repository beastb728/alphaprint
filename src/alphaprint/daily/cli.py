"""`uv run alphaprint daily ...`: the evening routine and its last-run status."""

from __future__ import annotations

from datetime import date, datetime

import typer

from alphaprint.core.timeutil import now_ist

app = typer.Typer(no_args_is_help=True, help="Daily routine: collect, signals, paper step, "
                  "summary")

DATE = ["%Y-%m-%d"]


@app.command()
def run(
    date_: datetime = typer.Option(None, "--date", formats=DATE,
                                   help="Trading day, YYYY-MM-DD (default: today, IST)"),
    dry_run: bool = typer.Option(False, "--dry-run",
                                 help="No collectors, no writes to the stores (signals and paper "
                                      "run on a temporary copy), no report file, no Telegram"),
    account: str = typer.Option("default", help="Paper account"),
) -> None:
    """Run the evening routine (after 21:00 IST on a trading day).

    Collectors, mirror into the working store, signals (run id daily-YYYYMMDD), paper step,
    then the summary (report file + Telegram)."""
    from alphaprint.daily.config import DailyConfig
    from alphaprint.daily.runner import run_daily

    cfg = DailyConfig.from_env()
    day: date = date_.date() if date_ else now_ist().date()
    try:
        result = run_daily(day, cfg, dry_run=dry_run, account=account)
    except RuntimeError as exc:
        typer.echo(f"error: {exc}", err=True)
        raise typer.Exit(2) from None
    if result.text:
        typer.echo(result.text)
    else:
        for note in result.notes:
            typer.echo(note)
    raise typer.Exit(1 if result.failures else 0)


@app.command()
def status(n: int = typer.Option(1, help="How many recent runs to show")) -> None:
    """The last recorded run(s): steps, failures, report path, Telegram outcome."""
    from alphaprint.daily.config import DailyConfig
    from alphaprint.daily.runner import last_runs

    cfg = DailyConfig.from_env()
    runs = last_runs(cfg, n)
    if not runs:
        typer.echo(f"no daily runs recorded yet ({cfg.runs_log})")
        return
    for r in runs:
        failed = [s for s in r["steps"] if s["status"] == "failed"]
        state = "not a trading day" if not r["trading_day"] else (
            f"{len(failed)} failed step(s)" if failed else "all steps ok or skipped")
        typer.echo(f"{r['day']}  started {r['started_at'][:16]}  finished "
                   f"{(r['finished_at'] or '?')[:16]}  {state}")
        for s in r["steps"]:
            typer.echo(f"  {s['name']:18} {s['status']:8} {s['seconds']:>7.1f}s  "
                       f"{s['detail'][:110]}")
        for note in r.get("notes", []):
            typer.echo(f"  note: {note}")
        if r.get("report"):
            typer.echo(f"  report: {r['report']}")
        if r.get("telegram"):
            typer.echo(f"  telegram: {r['telegram']}")
    typer.echo(f"stores: market {cfg.market_store} | filings {cfg.filings_store} | crypto "
               f"{cfg.crypto_store} | work {cfg.work_store}")
