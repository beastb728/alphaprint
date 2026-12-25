"""Markdown reports and PNG charts for backtests and event studies, under data/reports/."""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Any

import matplotlib
import pandas as pd

from alphaprint.backtest.engine import BacktestResult
from alphaprint.backtest.event_study import EventStudyResult
from alphaprint.backtest.metrics import attribution, yearly_returns
from alphaprint.core import config

REPORTS_DIR = config.DATA_DIR / "reports"

# Colour-blind-safe pair plus neutral grey for the benchmarks.
_STRATEGY = "#1f5aa6"
_EW = "#d1781c"
_NIFTY = "#7a7a7a"


def _pct(x: Any, digits: int = 1) -> str:
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return "n/a"
    return f"{100 * x:.{digits}f}%"


def _num(x: Any, digits: int = 2) -> str:
    if x is None or (isinstance(x, float) and (math.isnan(x) or math.isinf(x))):
        return "n/a"
    return f"{x:,.{digits}f}"


def _inr(x: Any) -> str:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"₹{x:,.0f}"


def _table(df: pd.DataFrame) -> str:
    if df is None or df.empty:
        return "_none_\n"
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join("" if pd.isna(v) else str(v) for v in row) + " |")
    return "\n".join(lines) + "\n"


def equity_chart(result: BacktestResult, path: Path) -> Path:
    matplotlib.use("Agg")  # headless; set before pyplot loads
    import matplotlib.pyplot as plt

    eq = result.equity
    curve = eq["equity"] / result.config.initial_capital
    idx = pd.to_datetime(eq.index)
    fig, (ax, ax_dd) = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True,
                                    gridspec_kw={"height_ratios": [3, 1]})
    ax.plot(idx, curve.to_numpy(), color=_STRATEGY, lw=1.8, label="Strategy (after costs, tax)")
    bm = result.benchmarks
    if bm is not None and not bm.empty:
        for name, colour, label in (("ew", _EW, "Equal-weight universe"),
                                    ("nifty", _NIFTY, "Nifty proxy")):
            if f"{name}_ret" in bm:
                r = bm[f"{name}_ret"].copy()
                r.index = pd.to_datetime(r.index)
                r = r.reindex(idx).fillna(0.0)
                r.iloc[0] = 0.0  # every line starts at 1.0 on the first day
                ax.plot(idx, (1 + r).cumprod().to_numpy(), color=colour, lw=1.2, label=label)
    ax.axhline(1.0, color="#bbbbbb", lw=0.8)
    ax.set_ylabel("Growth of ₹1")
    ax.set_title(f"Backtest {result.start} to {result.end}"
                 + (f" · signals run {result.run_id}" if result.run_id else ""), loc="left")
    ax.legend(frameon=False, loc="upper left")
    ax.grid(alpha=0.25)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
        ax_dd.spines[side].set_visible(False)
    dd = curve / curve.cummax() - 1
    ax_dd.fill_between(idx, dd.to_numpy() * 100, 0, color=_STRATEGY, alpha=0.3, lw=0)
    ax_dd.set_ylabel("Drawdown %")
    ax_dd.grid(alpha=0.25)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return path


def backtest_markdown(result: BacktestResult, png_name: str | None) -> str:
    m = result.metrics
    cfg = result.config
    lines = [f"# Backtest {result.start} to {result.end}", ""]
    codes = sorted(result.signals["signal_code"].unique()) if not result.signals.empty else []
    kinds = result.signals["kind"].value_counts().to_dict() if not result.signals.empty else {}
    run = f"run `{result.run_id}`, " if result.run_id else ""
    lines += [(f"Signals {run}{', '.join(codes) or 'none'} ({kinds}). Generated "
              f"{datetime.now().strftime('%Y-%m-%d %H:%M')}."), ""]
    lines += ["Entries fill at the next open after each signal's public time, with Indian "
              "delivery charges, liquidity slippage and capital-gains tax paid each financial "
              "year. Open positions are sold at the last close." if cfg.liquidate_at_end else
              "Entries fill at the next open after each signal's public time.", ""]
    if png_name:
        lines += [f"![Equity curve]({png_name})", ""]
    if not m:
        lines += ["No trading days in range.", ""]
        return "\n".join(lines)

    lines += ["## Summary", ""]
    rows = [("CAGR (after costs and tax)", _pct(m["cagr"])),
            ("CAGR before tax", _pct(m["cagr_pretax"])),
            ("CAGR before costs, slippage and tax", _pct(m["cagr_before_costs"])),
            ("Volatility", _pct(m["volatility"])),
            ("Sharpe (rf 6.5%)", _num(m["sharpe"])),
            ("Max drawdown", f"{_pct(m['max_drawdown'])} ({m['max_dd_peak']:%Y-%m-%d} to "
             f"{m['max_dd_trough']:%Y-%m-%d})" if m["max_dd_peak"] is not None else "n/a"),
            ("Final equity", f"{_inr(m['final_equity'])} from {_inr(cfg.initial_capital)}"),
            ("Turnover (one-way, per year)", f"{_num(m['turnover_pa'], 1)}x"),
            ("Cost drag (charges + slippage)", (f"{_pct(m['cost_drag'])} a year "
             f"({_inr(m['total_costs'])} charges, {_inr(m['total_slippage'])} slippage)")),
            ("Tax drag", f"{_pct(m['tax_drag'])} a year ({_inr(m['total_tax'])} paid)"),
            ("Dividends (net of tax)", _inr(m["total_dividends"])),
            ("Hit rate (round trips with profit)", _pct(m["hit_rate"])),
            ("Mean trade return", _pct(m["mean_trade_return"], 2)),
            ("Avg holding (trading days)", _num(m["avg_holding_days"], 1)),
            ("Avg gross exposure / positions",
             f"{_pct(m['avg_gross_exposure'])} / {_num(m['avg_positions'], 1)}"),
            ("Independent events", "{independent} (trades {trades}, stocks {stocks}, entry "
             "days {entry_days}, episodes {episodes})".format(**m["events"])),
            ("Entries skipped", str(m["entries_skipped"]))]
    lines += ["| Metric | Value |", "|---|---|"] + [f"| {a} | {b} |" for a, b in rows] + [""]

    bench_rows = []
    for name, label in (("ew", "Equal-weight universe"), ("nifty", "Nifty proxy")):
        if f"bench_{name}" in m:
            bp, rel = m[f"bench_{name}"], m[f"rel_{name}"]
            bench_rows.append({"benchmark": label, "CAGR": _pct(bp["cagr"]),
                               "vol": _pct(bp["volatility"]), "Sharpe": _num(bp["sharpe"]),
                               "max DD": _pct(bp["max_drawdown"]),
                               "strategy excess CAGR": _pct(m[f"excess_cagr_{name}"]),
                               "beta": _num(rel["beta"]), "alpha": _pct(rel["alpha"]),
                               "info ratio": _num(rel["info_ratio"])})
    if bench_rows:
        lines += ["## Benchmarks", ""]
        src = result.benchmarks.attrs.get("nifty_source") if result.benchmarks is not None else None
        if src:
            lines += [f"Nifty proxy: {src}.", ""]
        lines += [_table(pd.DataFrame(bench_rows)), ""]

    yr = yearly_returns(result)
    if not yr.empty:
        lines += ["## Calendar-year returns", "",
                  _table(yr.map(_pct).reset_index()), ""]

    att = attribution(result.trades, cfg.initial_capital)
    lines += ["## Per-signal attribution", "",
              ("Round trips; P&L after charges, slippage and dividends, before capital-gains "
              "tax."), ""]
    if not att.empty:
        att = att.assign(hit_rate=att["hit_rate"].map(_pct),
                         mean_return=att["mean_return"].map(lambda x: _pct(x, 2)),
                         median_return=att["median_return"].map(lambda x: _pct(x, 2)),
                         total_pnl=att["total_pnl"].map(_inr),
                         pnl_pct_capital=att["pnl_pct_capital"].map(_pct),
                         avg_holding_days=att["avg_holding_days"].map(lambda x: _num(x, 1)))
    lines += [_table(att), ""]

    if result.taxes is not None and not result.taxes.empty:
        tx = result.taxes.copy()
        keep = [c for c in ("fy", "trades", "st_gains", "st_losses", "lt_gains", "lt_losses",
                            "exemption_used", "tax", "st_loss_carried", "lt_loss_carried")
                if c in tx.columns]
        tx = tx[keep]
        for c in keep:
            if c not in ("fy", "trades"):
                tx[c] = tx[c].map(_inr)
        lines += ["## Tax by financial year", "", _table(tx), ""]

    if result.trades is not None and not result.trades.empty:
        reasons = result.trades["exit_reason"].value_counts().rename_axis("exit reason")
        lines += ["## Exits", "", _table(reasons.reset_index(name="count")), ""]
    if result.skipped is not None and not result.skipped.empty:
        sk = result.skipped["reason"].value_counts().rename_axis("reason")
        lines += ["## Entries skipped", "", _table(sk.reset_index(name="count")), ""]
    if result.flags is not None and not result.flags.empty:
        fl = result.flags[result.flags["flag"] != "corporate_action"]
        if not fl.empty:
            counts = fl["flag"].value_counts().rename_axis("flag").reset_index(name="count")
            lines += ["## Data flags", "",
                      ("Stale = no bar while held (marked at last close); no_price_at_end = "
                      "likely delisted or suspended; suspicious_move = check corporate actions."),
                      "", _table(counts), ""]
            worst = fl[fl["flag"].isin(["no_price_at_end", "suspicious_move"])].head(30)
            if not worst.empty:
                lines += [_table(worst[["date", "symbol", "flag", "detail"]]), ""]
        ca = result.flags[result.flags["flag"] == "corporate_action"]
        if not ca.empty:
            lines += [f"{len(ca)} split/bonus share adjustments applied to held positions.", ""]

    lines += ["## Parameters", "", "| Parameter | Value |", "|---|---|"]
    for k, v in cfg.describe().items():
        lines.append(f"| {k} | {v} |")
    lines.append(f"| cost schedule | {cfg.cost_model.params() if hasattr(cfg.cost_model, 'params') else ''} |")
    lines.append("")
    return "\n".join(lines)


def write_backtest_report(result: BacktestResult, out_dir: Path | None = None,
                          stem: str | None = None) -> tuple[Path, Path | None]:
    out_dir = Path(out_dir or REPORTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or f"backtest_{result.run_id or 'signals'}_{result.start}_{result.end}"
    png = None
    if result.equity is not None and not result.equity.empty:
        png = equity_chart(result, out_dir / f"{stem}.png")
    md = out_dir / f"{stem}.md"
    md.write_text(backtest_markdown(result, png.name if png else None))
    return md, png


def event_study_markdown(res: EventStudyResult, title: str) -> str:
    lines = [f"# Event study: {title}", "",
             (f"Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}. Entry at the next open "
             "after each event's public time; exit at the open h trading days later. Abnormal "
             f"return = raw minus the {res.params.get('benchmark_source', res.benchmark)} "
             "over the same window. t-statistics cluster by entry date (t_date) and, as a "
             "stricter check, by entry month (t_month). mean_ar_net deducts a round trip of "
             f"charges ({_pct(res.params.get('round_trip_cost'), 2)} on "
             f"{_inr(res.params.get('trade_value'))}) plus twice the liquidity slippage."), ""]
    if res.summary.empty:
        lines += ["No events could be measured.", ""]
    else:
        s = res.summary.copy()
        for c in ("mean_ar", "median_ar", "se_date", "mean_raw", "mean_bench", "mean_ar_net"):
            s[c] = s[c].map(lambda x: _pct(x, 2))
        s["hit_rate"] = s["hit_rate"].map(_pct)
        for c in ("t_date", "t_month", "t_iid"):
            s[c] = s[c].map(_num)
        s["p_date"] = s["p_date"].map(lambda x: _num(x, 3))
        lines += [_table(s), ""]
    if not res.events.empty:
        stale = int(res.events["stale_exit"].sum())
        lines += [(f"{len(res.events)} events measured; {stale} with a stale exit price "
                  "(no bar at exit; marked at the last close)."), ""]
    if not res.dropped.empty:
        counts = res.dropped["reason"].value_counts().rename_axis("reason")
        lines += ["## Events not measured", "", _table(counts.reset_index(name="count")), ""]
    return "\n".join(lines)


def write_event_study_report(res: EventStudyResult, title: str, out_dir: Path | None = None,
                             stem: str | None = None) -> tuple[Path, Path | None]:
    out_dir = Path(out_dir or REPORTS_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = stem or "event_study_" + "".join(ch if ch.isalnum() else "_" for ch in title)[:60]
    md = out_dir / f"{stem}.md"
    md.write_text(event_study_markdown(res, title))
    csv = None
    if not res.events.empty:
        csv = out_dir / f"{stem}_events.csv"
        res.events.to_csv(csv, index=False)
    return md, csv
