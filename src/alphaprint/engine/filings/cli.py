"""`alphaprint engine filings ...`: collectors for insider trades, SAST and pledges, BSE announcements
(with preferential-allotment, auditor-resignation and rating classification), CRISIL rating
actions and SEBI orders.

Use a dev store while the workstreams run in parallel:
    ALPHAPRINT_STORE=data/dev/filings.duckdb uv run alphaprint engine filings backfill --start 2020-01-01
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

import duckdb
import typer

from alphaprint.core import config
from alphaprint.core.http import Fetcher
from alphaprint.core.store import Store
from alphaprint.engine.filings import bse, nse, pdfs, ratings, refdata, sebi
from alphaprint.engine.filings.common import LockedStore, ensure_tables, log

app = typer.Typer(no_args_is_help=True, help="Filings collectors (PIT, SAST, BSE, ratings, SEBI)")

SOURCES = ["nse_pit", "nse_pit_gg", "nse_sast29", "nse_sast31", "bse_ann", "bse_pdf", "crisil",
           "sebi"]
# CLI source name -> events.source value where they differ.
EVENT_SOURCE = {"sebi": sebi.SRC_SEBI}
# Sources that share a host run one after another in the same thread.
HOST_GROUPS = [
    ["nse_sast29", "nse_sast31", "nse_pit", "nse_pit_gg"],
    ["bse_ann"],      # api.bseindia.com
    ["bse_pdf"],      # www.bseindia.com attachments, paced separately
    ["crisil"],
    ["sebi"],
]
PDF_BATCH = 200


def _setup_logging(verbose: bool) -> None:
    logging.basicConfig(
        level=logging.INFO if verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s",
    )
    log.setLevel(logging.INFO)


# DuckDB's own caps (its defaults are 80% of RAM and one thread per core). Each thread pins its
# own blocks of large announcement payloads: the attachment queue query ran out of 1 GB with
# 12 threads, fits in 1 GB with 4 and in 512 MB with 2 (process peak ~0.8 GB). Long runs on a
# busy machine can lower both through the environment.
DUCKDB_MEMORY = os.environ.get("ALPHAPRINT_FILINGS_DUCKDB_MEMORY", "1GB")
DUCKDB_THREADS = int(os.environ.get("ALPHAPRINT_FILINGS_DUCKDB_THREADS", "4"))


def _open(store_path: Path | None) -> LockedStore:
    s = LockedStore(Store(store_path or config.STORE_PATH))
    s.execute(f"SET memory_limit = '{DUCKDB_MEMORY}'")
    s.execute(f"SET threads = {DUCKDB_THREADS}")
    ensure_tables(s)
    refdata.ensure_tables(s)
    pdfs.ensure_tables(s)
    ratings.ensure_tables(s)
    return s


def _resolver(store: LockedStore, fetcher: Fetcher, refresh: bool = False
              ) -> refdata.Resolver:
    res = refdata.Resolver.load(store)
    if refresh or len(res) == 0:
        try:
            counts = refdata.refresh(store, fetcher)
        except Exception:
            # A stale list only misses newly listed companies for a week; losing the whole
            # evening (NSE insider filings included) to a BSE refusal costs far more.
            if len(res) == 0:
                raise
            log.exception("refdata refresh failed; keeping the %d cached scrips", len(res))
            return res
        log.info("refdata refreshed: %s", counts)
        res = refdata.Resolver.load(store)
    return res


def _parse_date(s: str | None, default: date) -> date:
    return date.fromisoformat(s) if s else default


def _pdf_loop(store: LockedStore, fetcher: Fetcher, resolver: refdata.Resolver,
              ann_running: threading.Event, limit: int | None) -> int:
    """Parse attachments as the announcement backfill stores them, newest first, until the
    backfill has finished and nothing is pending (or `limit` attachments are done)."""
    total = 0
    while limit is None or total < limit:
        batch = PDF_BATCH if limit is None else min(PDF_BATCH, limit - total)
        n = pdfs.run_all(store, fetcher, resolver, batch)
        total += n
        if n == 0:
            if not ann_running.is_set():
                break
            time.sleep(60)
    return total


def _run_source(source: str, store: LockedStore, resolver: refdata.Resolver, start: date,
                end: date, force: bool, pdf_limit: int | None,
                ann_running: threading.Event | None = None) -> int:
    fetcher = Fetcher()
    if source in ("nse_pit", "nse_sast29", "nse_sast31"):
        return nse.collect_simple(store, fetcher, resolver, source, start, end, force)
    if source == "nse_pit_gg":
        return nse.collect_pit_gg(store, fetcher, resolver, start, end, force)
    if source == "bse_ann":
        return bse.collect(store, fetcher, resolver, start, end, force, newest_first=True)
    if source == "bse_pdf":
        if ann_running is None:
            return pdfs.run_all(store, fetcher, resolver, pdf_limit)
        return _pdf_loop(store, fetcher, resolver, ann_running, pdf_limit)
    if source == "crisil":
        return ratings.collect(store, fetcher, resolver, start, end, force)
    if source == "sebi":
        return sebi.collect_rss(store, fetcher, resolver) + \
            sebi.collect_listing(store, fetcher, resolver, start, end, force=force)
    raise typer.BadParameter(f"unknown source {source}")


@app.command()
def backfill(
    start: str = typer.Option("2020-01-01", help="First date (YYYY-MM-DD)"),
    end: str = typer.Option(None, help="Last date (default: today)"),
    source: list[str] = typer.Option(None, "--source", "-s",
                                     help=f"Repeatable; default all: {', '.join(SOURCES)}"),
    force: bool = typer.Option(False, help="Re-fetch windows already marked done"),
    pdf_limit: int = typer.Option(None, help="Max attachments for bse_pdf in this run"),
    store: Path = typer.Option(None, help="Store path (default: ALPHAPRINT_STORE)"),
    verbose: bool = typer.Option(True),
) -> None:
    """Resumable history backfill. Windows already done are skipped; sources on different
    hosts run in parallel threads, sources on one host run in order."""
    _setup_logging(verbose)
    d_start = _parse_date(start, date(2020, 1, 1))
    d_end = _parse_date(end, date.today())
    chosen = source or SOURCES
    unknown = [s for s in chosen if s not in SOURCES]
    if unknown:
        raise typer.BadParameter(f"unknown sources {unknown}; choose from {SOURCES}")
    s = _open(store)
    resolver = _resolver(s, Fetcher())
    results: dict[str, int | str] = {}
    ann_running = threading.Event()
    if "bse_ann" in chosen:
        ann_running.set()

    def run_group(group: list[str]) -> None:
        for src in group:
            if src not in chosen:
                continue
            try:
                # bse_pdf always goes through the batch loop (events rebuilt every batch); the
                # flag is unset when bse_ann isn't part of this run, so it stops at an empty queue.
                results[src] = _run_source(src, s, resolver, d_start, d_end, force, pdf_limit,
                                           ann_running)
            except Exception as exc:  # noqa: BLE001 - one failing source must not stop the rest
                log.exception("source %s failed", src)
                results[src] = f"failed: {exc}"
            finally:
                if src == "bse_ann":
                    ann_running.clear()

    threads = [threading.Thread(target=run_group, args=(g,), name="+".join(g)[:40])
               for g in HOST_GROUPS if any(x in chosen for x in g)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    s.close()
    for src, n in results.items():
        typer.echo(f"{src:12} {n}")


@app.command()
def daily(
    store: Path = typer.Option(None, help="Store path (default: ALPHAPRINT_STORE)"),
    source: list[str] = typer.Option(None, "--source", "-s",
                                     help="Repeatable: nse, bse_ann, crisil, sebi (default all)"),
    pdf_limit: int = typer.Option(300, help="Max attachments to parse per purpose"),
    verbose: bool = typer.Option(True),
) -> None:
    """Incremental run: last days of every source plus the SEBI RSS feed. Safe to repeat."""
    _setup_logging(verbose)
    s = _open(store)
    fetcher = Fetcher()
    last = s.last_fetch(refdata.SOURCE)
    stale = last is None or (datetime.now(last.tzinfo) - last).days >= 7
    resolver = _resolver(s, fetcher, refresh=stale)
    results: dict[str, int | str] = {}
    jobs: list[tuple[str, Callable[[], int]]] = [
        ("nse", lambda: nse.daily(s, Fetcher(), resolver)),
        ("bse_ann", lambda: bse.daily(s, Fetcher(), resolver)
         + pdfs.run_all(s, Fetcher(), resolver, pdf_limit)),
        ("crisil", lambda: ratings.daily(s, Fetcher(), resolver)),
        ("sebi", lambda: sebi.daily(s, Fetcher(), resolver)),
    ]

    def run(name: str, fn: Callable[[], int]) -> None:
        try:
            results[name] = fn()
        except Exception as exc:  # noqa: BLE001 - one failing source must not stop the rest
            log.exception("daily %s failed", name)
            results[name] = f"failed: {exc}"

    if source:
        unknown = [x for x in source if x not in {name for name, _ in jobs}]
        if unknown:
            raise typer.BadParameter(f"unknown daily sources {unknown}")
        jobs = [job for job in jobs if job[0] in source]
    threads = [threading.Thread(target=run, args=job, name=job[0]) for job in jobs]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    s.close()
    for name, n in results.items():
        typer.echo(f"{name:10} {n}")


@app.command()
def reparse(
    source: list[str] = typer.Option(None, "--source", "-s", help="Default: all"),
    clean: bool = typer.Option(False, help="Delete the sources' events first, so events a "
                               "fixed parser no longer emits disappear"),
    store: Path = typer.Option(None),
    verbose: bool = typer.Option(True),
) -> None:
    """Rebuild events from raw snapshots on disk (no network), e.g. after a parser fix."""
    _setup_logging(verbose)
    s = _open(store)
    resolver = refdata.Resolver.load(s)
    chosen = source or SOURCES
    if clean:
        event_sources = [EVENT_SOURCE.get(x, x) for x in chosen if x != "bse_pdf"]
        s.execute("DELETE FROM events WHERE list_contains(?::VARCHAR[], source)", [event_sources])
    out: dict[str, int] = {}
    out.update(nse.reparse(s, resolver, [x for x in chosen if x.startswith("nse_")]))
    if "bse_ann" in chosen:
        out["bse_ann"] = bse.reparse(s, resolver)
    if "crisil" in chosen:
        out["crisil"] = ratings.reparse(s, resolver)
    if "sebi" in chosen:
        out["sebi"] = sebi.reparse(s, resolver)
    s.close()
    for k, v in out.items():
        typer.echo(f"{k:12} {v}")


@app.command("refdata")
def refdata_cmd(store: Path = typer.Option(None), use_cache: bool = False) -> None:
    """Refresh the BSE scrip master and the NSE equity list used for ISIN mapping."""
    _setup_logging(True)
    s = _open(store)
    counts = refdata.refresh(s, Fetcher(), use_cache=use_cache)
    s.close()
    typer.echo(counts)


@app.command("pdfs")
def pdfs_cmd(limit: int = typer.Option(None, help="Max attachments per purpose"),
             purpose: list[str] = typer.Option(None, "--purpose", "-p",
                                               help=f"Default all: {', '.join(pdfs.PURPOSES)}"),
             store: Path = typer.Option(None)) -> None:
    """Parse BSE attachments: preferential allottees, auditor names, rating details, and
    allotment / EGM / fund-raising filings whose text does not say 'preferential'."""
    _setup_logging(True)
    s = _open(store)
    fetcher = Fetcher()
    resolver = refdata.Resolver.load(s)
    handled: list[str] = []
    for p in purpose or pdfs.PURPOSES:
        handled += pdfs.process(s, fetcher, p, limit)
    n = pdfs.rebuild_events(s, resolver, handled) if handled else 0
    s.close()
    typer.echo(f"attachments handled {len(handled)}, events rebuilt {n}")


@app.command()
def status(store: Path = typer.Option(None, help="Store (or a snapshot of it) to read")) -> None:
    """Coverage by source, event type and year, plus backfill progress."""
    with Store(store or config.STORE_PATH, read_only=True) as s:
        con = s.con
        typer.echo("events by source / type / year")
        for row in con.execute(
                "SELECT source, event_type, year(first_public_at) y, count(*), "
                "sum(CASE WHEN isin IS NOT NULL THEN 1 ELSE 0 END) "
                "FROM events GROUP BY ALL ORDER BY 1, 2, 3").fetchall():
            typer.echo(f"  {row[0]:12} {row[1]:24} {row[2]} {row[3]:>9,} (isin {row[4]:,})")
        try:
            typer.echo("progress")
            for row in con.execute(
                    "SELECT source, status, count(*), sum(rows), min(key), max(key) "
                    "FROM fil_progress GROUP BY ALL ORDER BY 1, 2").fetchall():
                typer.echo(f"  {row[0]:14} {row[1]:8} {row[2]:>6} windows, {row[3] or 0:>9,} "
                           f"rows  [{row[4]} .. {row[5]}]")
        except duckdb.CatalogException:
            typer.echo("  (no progress table)")
