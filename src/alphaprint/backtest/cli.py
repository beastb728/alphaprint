"""`uv run alphaprint backtest ...`: backtests, event studies and the paper ledger."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd
import typer

from alphaprint.backtest.benchmark import build_benchmarks
from alphaprint.backtest.engine import BacktestConfig, run_backtest
from alphaprint.backtest.event_study import DEFAULT_HORIZONS, event_study
from alphaprint.backtest.metrics import summarize
from alphaprint.backtest.paper import ledger_tables, paper_step
from alphaprint.backtest.report import write_backtest_report, write_event_study_report
from alphaprint.backtest.tax import HISTORICAL_REGIMES, IndianEquityTax
from alphaprint.core import config
from alphaprint.core.store import Store
from alphaprint.core.timeutil import at_ist

app = typer.Typer(no_args_is_help=True, help="Backtests, event studies and the paper ledger")


def _date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


def _codes(s: str | None) -> list[str] | None:
    return [c.strip() for c in s.split(",") if c.strip()] if s else None


def _config(capital: float, max_positions: int, max_weight: float, adv_cap: float,
            hold_days: int, liquidate: bool, historical_tax: bool) -> BacktestConfig:
    tax = IndianEquityTax(regimes=HISTORICAL_REGIMES) if historical_tax else IndianEquityTax()
    return BacktestConfig(initial_capital=capital, max_positions=max_positions,
                          max_weight=max_weight, adv_cap=adv_cap, default_hold_days=hold_days,
                          liquidate_at_end=liquidate, tax_model=tax)


@app.command()
def run(
    start: str = typer.Option(..., help="First trading day, YYYY-MM-DD"),
    end: str = typer.Option(..., help="Last trading day, YYYY-MM-DD"),
    signals_run: str = typer.Option(None, "--signals-run", help="run_id in the signals table "
                                    "(default: every run, duplicates removed)"),
    store: Path = typer.Option(None, help="Store path (default: $ALPHAPRINT_STORE)"),
    codes: str = typer.Option(None, help="Only these signal codes, comma separated"),
    capital: float = typer.Option(1_000_000.0, help="Starting cash, rupees"),
    max_positions: int = typer.Option(20),
    max_weight: float = typer.Option(0.10, help="Max fraction of equity per stock"),
    adv_cap: float = typer.Option(0.02, help="Max order as a fraction of median daily value"),
    hold_days: int = typer.Option(40, help="Default hold in trading days"),
    liquidate: bool = typer.Option(True, help="Sell open positions at the last close"),
    historical_tax: bool = typer.Option(False, help="Pre-July-2024 rates for older sales"),
    rf: float = typer.Option(0.065, help="Annual risk-free rate for Sharpe"),
    out_dir: Path = typer.Option(None, help="Report folder (default: data/reports)"),
) -> None:
    """Simulate the account on stored signals and write a markdown report and equity PNG."""
    s, e = _date(start), _date(end)
    cfg = _config(capital, max_positions, max_weight, adv_cap, hold_days, liquidate,
                  historical_tax)
    with Store(store or config.STORE_PATH, read_only=True) as st:
        result = run_backtest(st, s, e, run_id=signals_run, codes=_codes(codes), config=cfg)
        # Extra history so the Nifty proxy can rank by trailing liquidity from day one.
        result.benchmarks = build_benchmarks(st, s - timedelta(days=120), e)
    result.metrics = summarize(result, rf=rf)
    md, png = write_backtest_report(result, out_dir)
    m = result.metrics
    if m:
        typer.echo(f"CAGR {m['cagr']:.2%}  Sharpe {m['sharpe']:.2f}  max DD "
                   f"{m['max_drawdown']:.2%}  trades {m['events']['trades']}  independent "
                   f"{m['events']['independent']}")
    else:
        typer.echo("no trading days in range")
    typer.echo(f"report: {md}")
    if png:
        typer.echo(f"chart:  {png}")


@app.command("event-study")
def event_study_cmd(
    store: Path = typer.Option(None, help="Store path (default: $ALPHAPRINT_STORE)"),
    signals_run: str = typer.Option(None, "--signals-run", help="Use signals from this run"),
    codes: str = typer.Option(None, help="Signal codes, comma separated"),
    kind: str = typer.Option("long_entry", help="Signal kind to study"),
    event_type: str = typer.Option(None, help="Study raw events of this type instead"),
    group_by: str = typer.Option(None, help="Payload key to split raw events by"),
    csv: Path = typer.Option(None, help="CSV with isin or symbol and ts columns instead"),
    start: str = typer.Option(None, help="Events public on or after, YYYY-MM-DD"),
    end: str = typer.Option(None, help="Events public on or before, YYYY-MM-DD"),
    horizons: str = typer.Option(",".join(map(str, DEFAULT_HORIZONS)),
                                 help="Trading days, comma separated"),
    benchmark: str = typer.Option("ew", help="ew (equal-weight universe) or nifty (proxy)"),
    title: str = typer.Option(None, help="Report title"),
    out_dir: Path = typer.Option(None, help="Report folder (default: data/reports)"),
) -> None:
    """Abnormal returns at +1/+5/+20/+60 trading days from the next open, date-clustered."""
    lo = at_ist(_date(start), time(0)) if start else None
    hi = at_ist(_date(end) + timedelta(days=1), time(0)) if end else None
    with Store(store or config.STORE_PATH, read_only=True) as st:
        if csv is not None:
            events = pd.read_csv(csv)
            label = title or csv.stem
        elif event_type:
            events = st.events(as_of=hi or at_ist(date.today() + timedelta(days=1), time(0)),
                               types=[event_type], since=lo)
            events["group"] = (events["payload"].map(lambda p: str(p.get(group_by)))
                               if group_by and not events.empty else event_type)
            label = title or f"{event_type} events"
        else:
            events = st.signals(run_id=signals_run, codes=_codes(codes),
                                asset_classes=["in_equity"])
            if not events.empty:
                events = events[events["kind"] == kind]
            label = title or f"signals {codes or 'all'} ({kind}) run {signals_run or 'all'}"
        if not events.empty and "ts" not in events.columns:
            ts_col = "as_of" if "as_of" in events.columns else "first_public_at"
            ts = pd.to_datetime(events[ts_col], utc=True)
            keep = pd.Series(True, index=events.index)
            if lo is not None:
                keep &= ts >= pd.Timestamp(lo)
            if hi is not None:
                keep &= ts < pd.Timestamp(hi)
            events = events[keep]
        if events.empty:
            typer.echo("no events")
            raise typer.Exit(1)
        res = event_study(st, events, horizons=[int(h) for h in horizons.split(",")],
                          benchmark=benchmark)
    md, out_csv = write_event_study_report(res, label, out_dir)
    if not res.summary.empty:
        overall = res.summary[res.summary["group"] == "all"]
        for r in overall.itertuples(index=False):
            typer.echo(f"+{r.horizon:<3} n={r.n:<5} dates={r.dates:<5} mean AR {r.mean_ar:+.2%} "
                       f"t(date)={r.t_date:.2f}  net {r.mean_ar_net:+.2%}")
    typer.echo(f"report: {md}")
    if out_csv:
        typer.echo(f"events: {out_csv}")


@app.command("paper-step")
def paper_step_cmd(
    date_: str = typer.Option(..., "--date", help="Step date, YYYY-MM-DD"),
    store: Path = typer.Option(None, help="Store path (default: $ALPHAPRINT_STORE)"),
    account: str = typer.Option("default", help="Paper account name"),
    signals_run: str = typer.Option(None, "--signals-run", help="Only signals from this run"),
    codes: str = typer.Option(None, help="Only these signal codes, comma separated"),
    capital: float = typer.Option(1_000_000.0, help="Starting cash (first step only)"),
    max_positions: int = typer.Option(20),
    max_weight: float = typer.Option(0.10),
    adv_cap: float = typer.Option(0.02),
    hold_days: int = typer.Option(40),
    force: bool = typer.Option(False, help="Recompute the latest step"),
) -> None:
    """Apply the day's signals at the next open and record the paper ledger (idempotent)."""
    cfg = _config(capital, max_positions, max_weight, adv_cap, hold_days, False, False)
    with Store(store or config.STORE_PATH) as st:
        res = paper_step(st, _date(date_), account=account, signals_run=signals_run,
                         codes=_codes(codes), config=cfg, force=force)
    state = "already recorded; nothing changed" if res.already_applied else (
        f"processed {', '.join(map(str, res.processed_days)) or 'no trading days'}")
    typer.echo(f"{res.account} {res.step_date}: {state}")
    typer.echo(f"cash {res.cash:,.0f}  equity {res.equity:,.0f}  positions "
               f"{len(res.positions)}  pending orders {res.pending}  new orders "
               f"{res.new_orders}  fills {len(res.fills)}")
    for w in res.warnings:
        typer.echo(f"note: {w}")
    if not res.fills.empty:
        typer.echo(res.fills[["trade_date", "symbol", "side", "quantity", "price", "costs",
                              "reason"]].to_string(index=False))


@app.command("paper-show")
def paper_show(
    store: Path = typer.Option(None, help="Store path (default: $ALPHAPRINT_STORE)"),
    account: str = typer.Option("default"),
) -> None:
    """Latest positions and the cash history of a paper account."""
    with Store(store or config.STORE_PATH) as st:
        t = ledger_tables(st, account)
    steps = t["bt_paper_steps"]
    if steps.empty:
        typer.echo("no paper steps yet")
        return
    last = steps["step_date"].max()
    typer.echo(steps[["step_date", "processed_through", "cash", "equity", "positions",
                      "new_orders", "fills"]].tail(10).to_string(index=False))
    pos = t["bt_paper_positions"]
    pos = pos[pos["step_date"] == last]
    if not pos.empty:
        typer.echo(pos[["symbol", "quantity", "entry_date", "entry_price", "exit_due",
                        "last_price", "market_value", "stale"]].to_string(index=False))
