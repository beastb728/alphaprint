"""Phase 1: the four standard intraday rules (I1-I4) on crypto and India history, after fees.

Run:  systemd-run --user --scope -q -p MemoryMax=5G -p MemorySwapMax=0 \
          uv run python research/intraday/run_phase1.py

Each rule runs alone on its own Rs 1 lakh account (RULES.md 0.6). Writes
research/intraday/phase1_results.json and phase1_tables.md (tables for the report), and stores
every trade in id_trades under run ids `phase1-*`.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from datetime import date
from pathlib import Path

import pandas as pd

from alphaprint.core.timeutil import now_ist
from alphaprint.intraday import config, store, universe
from alphaprint.intraday.backtest import candidates, metrics, passes, run_rule
from alphaprint.intraday.rules import LABELS, STANDARD

OUT = Path(__file__).resolve().parent
RULES = [r.name for r in STANDARD]


def log(msg: str) -> None:
    print(f"{now_ist():%H:%M:%S} {msg}", flush=True)


def fmt_rs(x: float) -> str:
    return f"{'−' if x < 0 else ''}₹{abs(x):,.0f}"


def row(label: str, m, raw, ok: bool | None = None, why: list[str] | None = None) -> str:
    """`raw` is the same rule run with no slippage and no fees: its raw edge."""
    pf = "∞" if m.profit_factor == float("inf") else f"{m.profit_factor:.2f}"
    verdict = "" if ok is None else ("**pass**" if ok else "fail: " + "; ".join(why or []))
    return (f"| {label} | {m.trades:,} | {m.win_rate:.0%} | {raw.avg_gross_pct:+.3f}% | "
            f"{m.avg_net_pct:+.3f}% | {fmt_rs(m.fees)} | **{fmt_rs(m.pnl)}** | "
            f"{pf} | {fmt_rs(m.max_drawdown)} | {fmt_rs(m.first_half)} / "
            f"{fmt_rs(m.second_half)} | {verdict} |")


HEAD = ("| Rule | Trades | Wins | Raw move per trade (no costs) | Net per trade (after costs) | "
        "Fees paid | **Net P&L** | Profit factor | Worst drop | 1st half / 2nd half | Verdict |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|")


def main() -> None:
    con = store.connect(read_only=True)
    results: dict = {"created": str(now_ist()), "crypto": {}, "india": {}}
    md: list[str] = []
    trades_out: list[pd.DataFrame] = []

    # ---------------------------------------------------------------- crypto
    coins = list(config.CRYPTO_COINS)
    log("crypto candidates")
    cc = candidates(con, "crypto", "1m", coins, STANDARD, config.CRYPTO_START, None, log)
    cz = candidates(con, "crypto", "1m", coins, STANDARD, config.CRYPTO_START, None,
                    zero_cost=True)
    last_day = max(c.day for c in cc)
    hold = config.CRYPTO_HOLDOUT_START
    md.append(f"### Crypto, 1-minute bars, {config.CRYPTO_START:%b %Y} – {last_day:%d %b %Y}\n")
    sections = [
        ("Development period, Jan 2020 – Jun 2025, base fees (0.10% a side)",
         {"end": hold}, False),
        ("Held-back period, Jul 2025 – Dec 2026, base fees (run once)", {"start": hold}, False),
        ("Whole period at Indian-exchange fees (0.30% a side)", {}, True),
    ]
    for title, span, stress in sections:
        md += [f"**{title}**\n", HEAD]
        for name in RULES:
            if name == "I4":
                continue  # India only
            res = run_rule(cc, name, stress=stress, tax=True, **span)
            m = metrics(res)
            raw = metrics(run_rule(cz, name, zero=True, **span))
            ok = why = None
            if span == {"end": hold} and not stress:
                h = metrics(run_rule(cc, name, start=hold, tax=True))
                ok, why = passes(m, "crypto", h)
                results["crypto"][name] = {"dev": asdict(m), "holdout": asdict(h),
                                           "passes": ok, "why": why}
                df = res.frame()
                df["run_id"] = "phase1-crypto-dev"
                trades_out.append(df)
            elif span == {"start": hold}:
                results["crypto"][name]["holdout_trades"] = m.trades
                df = res.frame()
                df["run_id"] = "phase1-crypto-holdout"
                trades_out.append(df)
            else:
                results["crypto"][name]["stress"] = asdict(m)
            md.append(row(f"{name} {LABELS[name]}", m, raw, ok, why))
        md.append("")
    # After-tax line and per-year split for the development period.
    md.append("**India's crypto tax, whole period, base fees.** Tax is 30% of every winning "
              "trade, and losing trades give no relief.\n")
    md.append("| Rule | Net before tax | Tax owed on the winning trades |\n|---|---|---|")
    for name in RULES[:3]:
        m = metrics(run_rule(cc, name, tax=True))
        md.append(f"| {name} {LABELS[name]} | {fmt_rs(m.pnl)} | {fmt_rs(m.pnl - m.after_tax)} |")
    md.append("\n**Net P&L by year, base fees**\n")
    years = sorted({c.day.year for c in cc})
    md.append("| Rule | " + " | ".join(map(str, years)) + " |\n|---|" + "---|" * len(years))
    for name in RULES[:3]:
        cells = []
        for y in years:
            m = metrics(run_rule(cc, name, start=date(y, 1, 1), end=date(y + 1, 1, 1)))
            cells.append(fmt_rs(m.pnl))
        md.append(f"| {name} {LABELS[name]} | " + " | ".join(cells) + " |")
    md.append("")
    del cc, cz

    # ---------------------------------------------------------------- India
    n100 = universe.universe(con, ("nifty100",))
    etf = [config.INDEX_ETF]
    today = now_ist().date()  # an unfinished session is never tested
    for interval in ("5m", "1m"):
        log(f"india {interval} candidates")
        ic = candidates(con, "india", interval, n100 + etf, STANDARD, None, today, log)
        iz = candidates(con, "india", interval, n100 + etf, STANDARD, None, today,
                        zero_cost=True)
        if not ic:
            continue
        days = sorted({c.day for c in ic})
        all_days = sorted({d for d, in con.execute(
            "SELECT DISTINCT CAST(timezone('Asia/Kolkata', ts) AS DATE) FROM id_bars "
            "WHERE market='india' AND interval=? AND symbol=?", [interval, etf[0]]).fetchall()
            if d < today})
        md.append(f"### India, {interval} bars, {all_days[0]:%d %b} – {all_days[-1]:%d %b %Y} "
                  f"({len(all_days)} sessions), Nifty 100\n")
        md.append(HEAD)
        for name in RULES:
            variants = [(name, set(n100), LABELS[name])]
            if name == "I2":
                variants = [(name, set(etf), "Intraday momentum, NIFTYBEES (main test)"),
                            (name, set(n100), "Intraday momentum, Nifty 100 stocks")]
            for rule, syms, label in variants:
                res = run_rule(ic, rule, symbols=syms)
                m = metrics(res, all_days)
                raw = metrics(run_rule(iz, rule, symbols=syms, zero=True), all_days)
                ok, why = passes(m, "india")
                key = f"{rule}_{interval}" + ("_etf" if syms == set(etf) else "")
                results["india"][key] = {"m": asdict(m), "raw": asdict(raw), "passes": ok,
                                         "why": why}
                md.append(row(f"{rule} {label}", m, raw, ok, why))
                df = res.frame()
                df["run_id"] = f"phase1-india-{interval}"
                trades_out.append(df)
        md.append("")
        log(f"india {interval}: {len(days)} days with candidates")
    con.close()

    (OUT / "phase1_results.json").write_text(json.dumps(results, indent=1, default=str))
    (OUT / "phase1_tables.md").write_text("\n".join(md) + "\n")
    log("tables written")

    # Record the trades in the intraday store.
    if "--no-store" not in sys.argv:
        allt = pd.concat([t for t in trades_out if not t.empty], ignore_index=True)
        with store.connect() as w:
            w.execute("DELETE FROM id_trades WHERE run_id LIKE 'phase1-%'")
            w.register("_t", allt)
            w.execute("INSERT INTO id_trades SELECT run_id, rule, market, symbol, day, side, "
                      "entry_ts, exit_ts, entry_price, exit_price, qty, fees, pnl, "
                      "pnl_after_tax, reason FROM _t")
            w.execute("INSERT OR REPLACE INTO id_runs VALUES ('phase1', ?, 'backtest', ?, ?)",
                      [now_ist(), json.dumps({"rules": RULES}),
                       json.dumps(results, default=str)])
        log(f"stored {len(allt):,} trades")


if __name__ == "__main__":
    main()
