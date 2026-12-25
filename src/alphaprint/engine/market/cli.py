"""`uv run alphaprint engine market ...`: market-data collectors (prices, securities, corporate
actions, bulk/block deals, surveillance lists, IPO anchors).

Set ALPHAPRINT_STORE=data/dev/market.duckdb during development.
"""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import typer

from alphaprint.core.timeutil import now_ist

app = typer.Typer(no_args_is_help=True, help="Market data: NSE prices, deals, surveillance, IPOs")

ALL_SOURCES = ["securities", "prices", "corporate_actions", "deals", "surveillance", "ipo",
               "indices", "mcap"]
MODULES = {"securities": "securities", "prices": "prices", "corporate_actions": "corpactions",
           "deals": "deals", "surveillance": "surveillance", "ipo": "ipo",
           "indices": "indices", "mcap": "mcap"}
BACKFILL_ORDER = ["securities", "deals", "corporate_actions", "indices", "surveillance", "ipo",
                  "prices", "mcap"]


def _parse_sources(source: str | None, default: list[str]) -> list[str]:
    if not source:
        return default
    names = [s.strip() for s in source.split(",") if s.strip()]
    bad = [n for n in names if n not in ALL_SOURCES]
    if bad:
        raise typer.BadParameter(f"unknown source(s) {bad}; choose from {ALL_SOURCES}")
    return names


def _date(value: str | None, default: date) -> date:
    return date.fromisoformat(value) if value else default


def _run(name: str, start: date, end: date, store: Path | None, offline: bool,
         force: bool, ocr: bool = False) -> None:
    import importlib

    typer.echo(f"== {name} {start} .. {end}{' (offline)' if offline else ''}")
    module = importlib.import_module(f"alphaprint.engine.market.{MODULES[name]}")
    if name == "securities":
        stats = module.collect(store_path=store, offline=offline)
    elif name == "ipo":
        stats = module.collect_range(start, end, store_path=store, offline=offline, force=force,
                                     allow_ocr=ocr)
    else:
        stats = module.collect_range(start, end, store_path=store, offline=offline, force=force)
    typer.echo(f"   {name}: {stats}")


@app.command()
def backfill(
    start: str = typer.Option("2020-01-01", help="First date (ISO)"),
    end: str = typer.Option(None, help="Last date (ISO); default yesterday"),
    source: str = typer.Option(None, help=f"Comma-separated subset of {ALL_SOURCES}"),
    store: Path = typer.Option(None, help="Store path (default: $ALPHAPRINT_STORE)"),
    offline: bool = typer.Option(False, help="Re-parse raw files only, no network"),
    force: bool = typer.Option(False, help="Re-process keys already in fetch_log"),
    ocr: bool = typer.Option(False, help="OCR scanned anchor PDFs inline (slow; see ipo-ocr)"),
) -> None:
    """Load history. Resumable: keys already in fetch_log or the raw cache are not fetched
    again. Small event sources run first, prices (hours at 3 s a request) last."""
    s, e = _date(start, date(2020, 1, 1)), _date(end, now_ist().date() - timedelta(days=1))
    for name in _parse_sources(source, BACKFILL_ORDER):
        _run(name, s, e, store, offline, force, ocr)


@app.command()
def daily(
    days: int = typer.Option(7, help="Look-back window in days (re-checks recent files)"),
    source: str = typer.Option(None, help=f"Comma-separated subset of {ALL_SOURCES}"),
    store: Path = typer.Option(None, help="Store path (default: $ALPHAPRINT_STORE)"),
) -> None:
    """Run after 21:00 IST: today's bhavcopy and delivery, bulk/block deals, surveillance
    lists, corporate actions, IPO anchors and the securities master."""
    from alphaprint.engine.market import deals, surveillance

    today = now_ist().date()
    start = today - timedelta(days=days)
    for name in _parse_sources(source, ALL_SOURCES):
        # corporate actions and IPOs are announced ahead: look 90 days forward
        end = today + timedelta(days=90) if name in ("corporate_actions", "ipo") else today
        # IPOs: re-read recent issues until they list, so lock-in dates firm up
        begin = today - timedelta(days=60) if name == "ipo" else start
        if name == "mcap":  # the month's first session plus today's file
            from alphaprint.engine.market import mcap

            stats = mcap.collect_range(start, today, store_path=store, extra_dates=[today]
                                       if today.weekday() < 5 else [])
            typer.echo(f"   mcap: {stats}")
            continue
        _run(name, begin, end, store, False, False, ocr=True)
        if name == "deals":
            typer.echo(f"   live deals: {deals.collect_live(store_path=store)}")
        if name == "surveillance":
            typer.echo(f"   live lists: {surveillance.collect_live(store_path=store)}")


@app.command()
def reparse(
    source: str = typer.Option(None, help=f"Comma-separated subset of {ALL_SOURCES}"),
    start: str = typer.Option("2020-01-01"),
    end: str = typer.Option(None),
    store: Path = typer.Option(None),
) -> None:
    """Rebuild tables from raw files on disk, without the network."""
    s, e = _date(start, date(2020, 1, 1)), _date(end, now_ist().date())
    for name in _parse_sources(source, BACKFILL_ORDER):
        _run(name, s, e, store, True, True, ocr=True)  # OCR text is cached: cheap


@app.command()
def finalize(store: Path = typer.Option(None)) -> None:
    """After a backfill (offline): re-derive delisted ISINs and symbol history, rights factors,
    corporate actions on older ISINs, missing event ISINs, surveillance events."""
    from alphaprint.engine.market import finalize as fin

    typer.echo(fin.run(store))


@app.command(name="ipo-ocr")
def ipo_ocr(
    start: str = typer.Option("2022-01-01"),
    end: str = typer.Option(None),
    store: Path = typer.Option(None),
) -> None:
    """Re-parse anchor reports that are scanned images, with tesseract OCR, from the raw cache
    (no network)."""
    from alphaprint.engine.market import ipo

    s, e = _date(start, date(2022, 1, 1)), _date(end, now_ist().date())
    typer.echo(ipo.ocr_pending(s, e, store_path=store))


@app.command()
def status(store: Path = typer.Option(None)) -> None:
    """Coverage by year for prices and each event type, plus fetch-log totals."""
    from alphaprint.engine.market.report import coverage

    typer.echo(coverage(store))
