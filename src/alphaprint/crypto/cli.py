"""`uv run alphaprint crypto ...`: collectors, signals S7/S8 and the crypto backtest.

During development run with the crypto dev store:
    ALPHAPRINT_STORE=data/dev/crypto.duckdb uv run alphaprint crypto backfill
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import typer

from alphaprint.core import config
from alphaprint.core.store import Store

app = typer.Typer(no_args_is_help=True, help="Crypto: Binance/Deribit collectors, S7, S8, backtest")

_STORE_HELP = "Store path (default: $ALPHAPRINT_STORE, else data/store.duckdb)"


def _parse_list(value: str | None) -> list[str] | None:
    return [v.strip().upper() for v in value.split(",") if v.strip()] if value else None


@app.command()
def backfill(
    start: str = typer.Option("2020-01-01", help="First day (YYYY-MM-DD)"),
    assets: str = typer.Option(None, help="Comma list of spot assets (default: whole universe)"),
    futures: str = typer.Option("BTC,ETH", help="Assets for futures history"),
    parts: str = typer.Option(None, help="Subset: spot,futures,oi,deribit,skew,unlocks"),
    offline: bool = typer.Option(False, help="Re-parse saved raw files only; no network"),
    store: Path = typer.Option(None, help=_STORE_HELP),
) -> None:
    """Download full history (2020+) into the cx_ tables. Safe to re-run."""
    from alphaprint.crypto.pipeline import backfill as run
    from alphaprint.crypto.rawio import RawFetcher

    with Store(store or config.STORE_PATH) as s:
        typer.echo(f"store: {s.path}")
        raw = RawFetcher(s, offline=offline)
        run(s, start=date.fromisoformat(start), assets=_parse_list(assets),
            futures_assets=_parse_list(futures) or [],
            parts=[p.lower() for p in (_parse_list(parts) or [])] or None, raw=raw,
            log=typer.echo)


@app.command()
def collect(
    assets: str = typer.Option(None, help="Comma list of spot assets (default: whole universe)"),
    store: Path = typer.Option(None, help=_STORE_HELP),
) -> None:
    """Daily incremental update of every source, plus a live Deribit skew snapshot."""
    from alphaprint.crypto.pipeline import collect as run

    with Store(store or config.STORE_PATH) as s:
        typer.echo(f"store: {s.path}")
        run(s, assets=_parse_list(assets), log=typer.echo)


@app.command()
def status(store: Path = typer.Option(None, help=_STORE_HELP)) -> None:
    """Coverage of every collected series."""
    from alphaprint.crypto.pipeline import coverage

    with Store(store or config.STORE_PATH, read_only=True) as s:
        for series, symbol, first, last, n in coverage(s):
            typer.echo(f"{series:22} {symbol:18} {first} .. {last}  {n:>7,}")


@app.command()
def signals(
    start: str = typer.Option("2020-01-01", help="First day"),
    end: str = typer.Option(None, help="Last day (default: today)"),
    min_pct: float = typer.Option(1.0, help="S7: team+investor unlock size, % of total supply"),
    write: bool = typer.Option(True, help="Save outputs with Store.write_signals"),
    s8: bool = typer.Option(False, "--s8/--no-s8", help="Also run S8 (off: it hurt after tax)"),
    store: Path = typer.Option(None, help=_STORE_HELP),
) -> None:
    """Run S7 (unlock veto), and S8 (crash-risk throttle) if asked, and print the latest state."""
    from alphaprint.crypto.features import build_features, store_features
    from alphaprint.crypto.signals import S7Params, run_s7, run_s8
    from alphaprint.crypto.unlocks import load_unlocks, store_unlocks

    d0 = date.fromisoformat(start)
    d1 = date.fromisoformat(end) if end else datetime.now(UTC).date()
    with Store(store or config.STORE_PATH) as s:
        unlocks = load_unlocks()
        store_unlocks(s, unlocks)
        feats = build_features(s)
        store_features(s, feats)
        s7 = run_s7(unlocks, d0, d1, S7Params(min_pct_supply=min_pct))
        s8_out = run_s8(feats, d0, d1) if s8 else []
        run_id = f"crypto-{datetime.now(UTC):%Y%m%dT%H%M%S}"
        if write:
            s.write_signals(s7 + s8_out, run_id)
        s8_note = len(s8_out) if s8 else "off"
        typer.echo(f"S7 veto windows: {len(s7)}; S8 throttle days: {s8_note}; run_id {run_id}")
        now = datetime.now(UTC)
        active = [o for o in s7 if o.as_of <= now and (o.expires_at is None or o.expires_at > now)]
        for o in active:
            typer.echo(f"  VETO {o.symbol:6} until {o.expires_at:%Y-%m-%d}: {o.reason}")
        if s8_out:
            last = max(s8_out, key=lambda o: o.as_of)
            typer.echo(f"  latest S8 throttle {last.strength:.2f} at {last.as_of:%Y-%m-%d}: "
                       f"{last.reason}")
        if not feats.empty:
            typer.echo(f"  latest features ({feats['day'].max()}):")
            typer.echo(feats.tail(1).T.to_string(header=False))


@app.command()
def backtest(
    start: str = typer.Option("2020-01-01", help="First day"),
    end: str = typer.Option(None, help="Last day (default: last closed candle)"),
    fee: float = typer.Option(0.001, help="Exchange fee per side, fraction (0.001 = 0.1%)"),
    slippage: float = typer.Option(0.0005, help="Slippage per side, fraction"),
    min_pct: float = typer.Option(1.0, help="S7 threshold, % of total supply"),
    out: Path = typer.Option(Path("data/reports/crypto"), help="Report folder"),
    store: Path = typer.Option(None, help=_STORE_HELP),
) -> None:
    """Backtest the BTC/ETH core + altcoin sleeve with S7 and S8 after fees and India tax."""
    from alphaprint.crypto.backtest import BacktestConfig
    from alphaprint.crypto.report import run_report

    cfg = BacktestConfig(fee_rate=fee, slippage=slippage, s7_min_pct=min_pct)
    with Store(store or config.STORE_PATH, read_only=True) as s:
        path = run_report(s, cfg, date.fromisoformat(start),
                          date.fromisoformat(end) if end else None, out, log=typer.echo)
    typer.echo(f"report: {path}")
