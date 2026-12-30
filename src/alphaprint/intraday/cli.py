"""Intraday account CLI: `uv run python -m alphaprint.intraday.cli --help`.

Not mounted under the main `alphaprint` command yet: that needs a one-line change to the shared
src/alphaprint/cli.py, which this workstream does not edit without asking.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import typer

from alphaprint.intraday import binance_1m, config, store, universe, yahoo

app = typer.Typer(no_args_is_help=True, help="Intraday paper account (separate Rs 1 lakh book)")


@app.command("crypto-history")
def crypto_history(start: str = typer.Option(str(config.CRYPTO_START)),
                   coins: str = typer.Option(",".join(config.CRYPTO_COINS))) -> None:
    """Load 1-minute bars from the Binance archive, start date to yesterday (UTC)."""
    with store.connect() as con:
        n = binance_1m.collect(con, coins.split(","), date.fromisoformat(start),
                               datetime.now(UTC).date())
        con.execute("CHECKPOINT")
    typer.echo(f"crypto bars stored: {n:,}")


@app.command("futures-history")
def futures_history(coins: str = typer.Option(",".join(config.CRYPTO_COINS)),
                    oi: bool = typer.Option(True)) -> None:
    """Funding rates (monthly) and 5-minute open interest (daily) from the Binance archive."""
    from alphaprint.intraday import futures

    today = datetime.now(UTC).date()
    with store.connect() as con:
        futures.collect_funding(con, coins.split(","), config.CRYPTO_START, today, log=typer.echo)
        if oi:
            futures.collect_oi(con, coins.split(","), futures.METRICS_START, today,
                               log=typer.echo)
        con.execute("CHECKPOINT")


@app.command("india-context")
def india_context(days: int = typer.Option(420)) -> None:
    """Refresh the universe, daily closes and gap-fade skip days from the other stores."""
    with store.connect() as con:
        syms = universe.refresh_universe(con, log=typer.echo)
        since = date.today() - timedelta(days=days)
        typer.echo(f"universe: {len(syms)} symbols")
        typer.echo(f"daily rows: {universe.refresh_daily(con, syms, since, typer.echo):,}")
        typer.echo(f"skip days: {universe.refresh_skip_days(con, syms, since, typer.echo):,}")


@app.command("india-history")
def india_history(days_5m: int = typer.Option(59), days_1m: int = typer.Option(29)) -> None:
    """First pull of Indian intraday history from Yahoo (about 6 requests per symbol)."""
    with store.connect() as con:
        syms = universe.universe(con)
        counts = yahoo.collect(con, syms, {"5m": days_5m, "1m": days_1m}, log=typer.echo)
        con.execute("CHECKPOINT")
    typer.echo(f"india bars stored: {counts}")


@app.command("archive")
def archive(days: int = typer.Option(7),
            context: bool = typer.Option(True, help="Also copy daily closes and skip days "
                                         "from the market and filings stores")) -> None:
    """Nightly archive: the last `days` of Indian 1-minute bars for the whole universe (Yahoo
    keeps them about 30 days; re-fetching a week covers missed nights), 5-minute bars built
    from them, and the last week of crypto 1-minute bars."""
    with store.connect() as con:
        syms = universe.refresh_universe(con, log=typer.echo) if context else \
            universe.universe(con)
        if context:  # first, so the other workstreams' stores are held for seconds only
            since = date.today() - timedelta(days=30)
            universe.refresh_daily(con, syms, since, typer.echo)
            universe.refresh_skip_days(con, syms, since, typer.echo)
        counts = yahoo.collect(con, syms, {"1m": days}, log=typer.echo)
        start = datetime.now(UTC) - timedelta(days=days)
        typer.echo(f"5m bars built: {store.resample_5m(con, 'india', start):,}")
        today = datetime.now(UTC).date()
        n = binance_1m.collect(con, list(config.CRYPTO_COINS), today - timedelta(days=days),
                               today, log=typer.echo)
        con.execute("CHECKPOINT")
    typer.echo(f"archived: india {counts}, crypto {n:,}")


@app.command("replay")
def replay(day: str = typer.Option(None, help="Session day (default: the latest weekday "
                                    "for India, yesterday UTC for crypto)"),
           market: str = typer.Option("both")) -> None:
    """Evening replay of the paper account for one day."""
    from alphaprint.intraday import paper

    with store.connect() as con:
        for m in (("india", "crypto") if market == "both" else (market,)):
            if day:
                d = date.fromisoformat(day)
            elif m == "crypto":
                d = datetime.now(UTC).date() - timedelta(days=1)
            else:
                d = date.today()
                while d.weekday() >= 5:
                    d -= timedelta(days=1)
            if m == "india" and d.weekday() >= 5:
                continue
            paper.replay(con, d, m, log=typer.echo)


if __name__ == "__main__":
    app()
