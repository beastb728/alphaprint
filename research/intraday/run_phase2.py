"""Phase 2, crypto: liquidation snap-back (I5) and funding-settlement drift (I6), after fees.

Run:  systemd-run --user --scope -q -p MemoryMax=5G -p MemorySwapMax=0 \
          uv run python research/intraday/run_phase2.py

Same method as Phase 1 (each rule alone on a Rs 1 lakh account; judged on Jan 2020 - Jun 2025;
Jul 2025 - Dec 2026 held back and run once). Two side checks, clearly not the approved rules:
  I5-24h   the same snap-back rule over the whole UTC day instead of the 14:30-21:00 window;
  I6-peek  the funding rule using the final 16:00 rate (not known at 15:30: an upper bound).
Writes phase2_results.json and phase2_tables.md, and stores trades as run ids `phase2-*`.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from datetime import date, time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_phase1 import HEAD, fmt_rs, log, row

from alphaprint.core.timeutil import now_ist
from alphaprint.intraday import config, store
from alphaprint.intraday.backtest import candidates, metrics, passes, run_rule
from alphaprint.intraday.config import Session
from alphaprint.intraday.rules import FundingDrift, LiquidationSnapBack

OUT = Path(__file__).resolve().parent
DAY_24H = Session("crypto", config.CRYPTO.tz, time(0, 0), time(23, 59), time(23, 59))
LABELS = {"I5": "Liquidation snap-back", "I6": "Funding-settlement drift",
          "I5-24h": "Snap-back, whole day (side check)",
          "I6-peek": "Funding drift using the final rate (peeks; side check)"}


def main() -> None:
    con = store.connect(read_only=True)
    coins = list(config.CRYPTO_COINS)
    hold = config.CRYPTO_HOLDOUT_START
    start = config.CRYPTO_START
    window_rules = (LiquidationSnapBack(), FundingDrift(), FundingDrift(name="I6-peek",
                                                                        peek=True))
    log("window candidates")
    cw = candidates(con, "crypto", "1m", coins, window_rules, start, None, log,
                    crypto_extras=True)
    cwz = candidates(con, "crypto", "1m", coins, window_rules, start, None,
                     zero_cost=True, crypto_extras=True)
    log("24h candidates")
    day_rule = (LiquidationSnapBack(name="I5-24h"),)
    cd = candidates(con, "crypto", "1m", coins, day_rule, start, None, log,
                    crypto_extras=True, session=DAY_24H)
    cdz = candidates(con, "crypto", "1m", coins, day_rule, start, None, zero_cost=True,
                     crypto_extras=True, session=DAY_24H)
    cands, zeros = cw + cd, cwz + cdz
    oi_rows = con.execute("SELECT symbol, min(ts), count(*) FROM id_oi GROUP BY 1 ORDER BY 1"
                          ).fetchall()
    fund_rows = con.execute("SELECT symbol, min(funding_time), max(funding_time), count(*) "
                            "FROM id_funding GROUP BY 1 ORDER BY 1").fetchall()
    con.close()
    last_day = max(c.day for c in cands)
    rules = ["I5", "I6", "I5-24h", "I6-peek"]

    results: dict = {"created": str(now_ist()), "rules": {},
                     "oi_coverage": [(s, str(t), n) for s, t, n in oi_rows],
                     "funding_coverage": [(s, str(a), str(b), n) for s, a, b, n in fund_rows]}
    md = [f"### Crypto, 1-minute bars, {start:%b %Y} – {last_day:%d %b %Y}\n"]
    sections = [
        ("Judged period, Jan 2020 – Jun 2025, base fees (0.10% a side)", {"end": hold},
         False),
        ("Held-back period, Jul 2025 – Dec 2026, base fees (run once)", {"start": hold},
         False),
        ("Whole period at Indian-exchange fees (0.30% a side)", {}, True),
    ]
    trades_out: list[pd.DataFrame] = []
    for title, span, stress in sections:
        md += [f"**{title}**\n", HEAD]
        for name in rules:
            res = run_rule(cands, name, stress=stress, tax=True, **span)
            m = metrics(res)
            raw = metrics(run_rule(zeros, name, zero=True, **span))
            ok = why = None
            if span == {"end": hold} and not stress:
                h = metrics(run_rule(cands, name, start=hold, tax=True))
                ok, why = passes(m, "crypto", h)
                results["rules"][name] = {"dev": asdict(m), "dev_raw": asdict(raw),
                                          "holdout": asdict(h), "passes": ok, "why": why}
            elif span == {"start": hold}:
                results["rules"][name]["holdout_raw"] = asdict(raw)
            else:
                results["rules"][name]["stress"] = asdict(m)
            if not stress:
                df = res.frame()
                df["run_id"] = "phase2-crypto-" + ("dev" if "end" in span else "holdout")
                trades_out.append(df)
            md.append(row(f"{name} {LABELS[name]}", m, raw, ok, why))
        md.append("")

    md.append("**India's crypto tax, whole period, base fees**\n")
    md.append("| Rule | Net before tax | Tax owed on the winning trades |\n|---|---|---|")
    for name in rules:
        m = metrics(run_rule(cands, name, tax=True))
        md.append(f"| {name} {LABELS[name]} | {fmt_rs(m.pnl)} | {fmt_rs(m.pnl - m.after_tax)} |")
    years = sorted({c.day.year for c in cands})
    md.append("\n**Net P&L by year, base fees** (each year a fresh ₹1 lakh)\n")
    md.append("| Rule | " + " | ".join(map(str, years)) + " |\n|---|" + "---|" * len(years))
    for name in rules:
        cells = [fmt_rs(metrics(run_rule(cands, name, start=date(y, 1, 1),
                                         end=date(y + 1, 1, 1))).pnl) for y in years]
        md.append(f"| {name} {LABELS[name]} | " + " | ".join(cells) + " |")
    md.append("\n**Trades by coin and exit, whole period, base fees**\n")
    md.append("| Rule | Coin | Trades | Net P&L | Target | Stop | Time |\n|---|---|---|---|---|---|---|")
    for name in rules:
        df = run_rule(cands, name).frame()
        for coin, g in df.groupby("symbol"):
            rc = g["reason"].value_counts()
            md.append(f"| {name} | {coin} | {len(g)} | {fmt_rs(g['pnl'].sum())} | "
                      f"{rc.get('target', 0)} | {rc.get('stop', 0)} | "
                      f"{rc.get('max_hold', 0) + rc.get('time', 0) + rc.get('end', 0)} |")
    md.append("")

    (OUT / "phase2_results.json").write_text(json.dumps(results, indent=1, default=str))
    (OUT / "phase2_tables.md").write_text("\n".join(md) + "\n")
    log("tables written")
    if "--no-store" not in sys.argv:
        allt = pd.concat([t for t in trades_out if not t.empty], ignore_index=True)
        with store.connect() as w:
            w.execute("DELETE FROM id_trades WHERE run_id LIKE 'phase2-%'")
            w.register("_t", allt)
            w.execute("INSERT INTO id_trades SELECT run_id, rule, market, symbol, day, side, "
                      "entry_ts, exit_ts, entry_price, exit_price, qty, fees, pnl, "
                      "pnl_after_tax, reason FROM _t")
            w.execute("INSERT OR REPLACE INTO id_runs VALUES ('phase2-crypto', ?, 'backtest', "
                      "?, ?)", [now_ist(), json.dumps({"rules": rules}),
                                json.dumps(results, default=str)])
        log(f"stored {len(allt):,} trades")


if __name__ == "__main__":
    main()
