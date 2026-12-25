"""Markdown summary of a daily run. It reports what ran and what the signals and the paper book
recorded, as data; it never recommends a trade. Kept readable as plain text, because Telegram
receives it without parse_mode."""

from __future__ import annotations

from collections import Counter

from alphaprint.daily.config import DailyConfig

MAX_SIGNAL_LINES = 25
MAX_POSITION_LINES = 25
SKIP_TABLES = {"fetch_log", "meta"}


def _money(x: float | None) -> str:
    return "n/a" if x is None else f"₹{x:,.0f}"


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x:+.2%}"


def _status_mark(status: str) -> str:
    return {"ok": "OK", "failed": "FAILED", "skipped": "skipped"}.get(status, status)


def render(run, cfg: DailyConfig) -> str:
    title = f"# Alphaprint daily: {run.day.isoformat()}{' (DRY RUN)' if run.dry_run else ''}"
    lines: list[str] = [title, ""]
    end = run.finished_at.strftime("%H:%M") if run.finished_at else "?"
    lines.append(f"Run {run.started_at:%Y-%m-%d %H:%M}–{end} IST. "
                 f"Stores: {'merged ' + str(cfg.work_store) if cfg.merged else 'dev stores'}.")
    for note in run.notes:
        lines.append(f"- Note: {note}")
    lines.append("")
    if not run.trading_day:
        return "\n".join(lines).rstrip() + "\n"

    failures = run.failures
    lines.append("## Failures")
    if failures:
        for s in failures:
            lines.append(f"- {s.name}: {s.detail}")
            if s.data.get("log"):
                lines.append(f"  log: {s.data['log']}")
    else:
        lines.append("- none")
    lines.append("")

    lines.append("## Steps")
    for s in run.steps:
        took = f" ({s.seconds:.0f} s)" if s.seconds >= 1 else ""
        lines.append(f"- {s.name}: {_status_mark(s.status)}{took}"
                     f"{' — ' + s.detail if s.detail and s.status != 'failed' else ''}")
    lines.append("")

    lines.append("## Collected (new rows per table)")
    if not run.collected:
        lines.append("- no collector ran")
    for name, delta in run.collected.items():
        if delta is None:
            lines.append(f"- {name}: store unreadable after the run")
            continue
        shown = {t: n for t, n in delta.items() if t not in SKIP_TABLES}
        body = ", ".join(f"{t} {n:+,}" for t, n in shown.items()) or "no new rows"
        lines.append(f"- {name}: {body}")
    lines.append("")

    lines += _signals_section(run)
    lines += _paper_section(run)

    if run.telegram:
        lines.append(f"Telegram: {run.telegram}")
    if run.report_path:
        lines.append(f"Report: {run.report_path}")
    return "\n".join(lines).rstrip() + "\n"


def _signals_section(run) -> list[str]:
    lines = ["## Signals"]
    step = run.step("signals")
    if step is None or step.status != "ok":
        lines += ["- not available (signals step did not complete)", ""]
        return lines
    rows = step.data.get("outputs", [])
    lines.append(f"- run {step.data['run_id']}: {step.data['total']} signals with as_of "
                 f"{step.data['start']} .. {run.day}; {len(rows)} dated {run.day}")
    if rows:
        counts = Counter(f"{r['code']} {r['kind']}" for r in rows)
        lines.append("- by signal: " + ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))
        for r in rows[:MAX_SIGNAL_LINES]:
            who = r["symbol"] or r["isin"] or "market-wide"
            extra = f", hold {r['hold_days']}d" if r.get("hold_days") else ""
            extra += f", until {r['expires_at'][:10]}" if r.get("expires_at") else ""
            lines.append(f"  - {r['code']} {r['kind']} {who}{extra}: {r['reason'][:140]}")
        if len(rows) > MAX_SIGNAL_LINES:
            lines.append(f"  - … {len(rows) - MAX_SIGNAL_LINES} more in the signals table")
    lines.append("")
    return lines


def _paper_section(run) -> list[str]:
    lines = ["## Paper book"]
    step = run.step("paper")
    if step is None:
        return lines + ["- not run", ""]
    if step.status != "ok":
        return lines + [f"- {_status_mark(step.status)}: {step.detail}", ""]
    d = step.data
    equity, prev, initial = d["equity"], d.get("prev_equity"), d.get("initial")
    day_change = (equity / prev - 1) if prev else None
    total = (equity / initial - 1) if initial else None
    lines.append(f"- account {d['account']}: equity {_money(equity)}, cash {_money(d['cash'])}")
    lines.append(f"- change since previous step ({d.get('prev_step') or 'none'}): "
                 f"{_pct(day_change)}; since start ({d.get('first_step')}, "
                 f"{_money(initial)}): {_pct(total)}")
    lines.append(f"- prices through {d.get('prices_through')}; new orders and veto windows "
                 f"{d['new_orders']}, "
                 f"pending {d['pending']}, fills {len(d['fills'])}"
                 f"{' (step was already recorded)' if d.get('already') else ''}")
    for w in d.get("warnings", []):
        lines.append(f"- engine note: {w}")
    if d["fills"]:
        lines.append("- fills:")
        for f in d["fills"]:
            lines.append(f"  - {f.get('trade_date', '')[:10]} {f.get('side')} {f.get('symbol')} "
                         f"{f.get('quantity', 0):,.0f} @ {f.get('price', 0):,.2f} "
                         f"(costs {f.get('costs', 0):,.0f}; {f.get('reason', '')})")
    pos = d["positions"]
    lines.append(f"- open positions: {len(pos)}")
    for p in pos[:MAX_POSITION_LINES]:
        cost = (p.get("entry_price") or 0) * (p.get("quantity") or 0)
        pnl = (p.get("market_value") or 0) - cost
        ret = (p["last_price"] / p["entry_price"] - 1) if p.get("entry_price") and \
            p.get("last_price") else None
        lines.append(f"  - {p.get('symbol')}: {p.get('quantity', 0):,.0f} sh, entry "
                     f"{p.get('entry_price') or 0:,.2f} on {str(p.get('entry_date'))[:10]}, "
                     f"last {p.get('last_price') or 0:,.2f}, "
                     f"P&L before costs {_money(pnl)} ({_pct(ret)}), "
                     f"exit due {str(p.get('exit_due'))[:10]}"
                     f"{' [stale price]' if p.get('stale') else ''}")
    if len(pos) > MAX_POSITION_LINES:
        lines.append(f"  - … {len(pos) - MAX_POSITION_LINES} more (`alphaprint backtest "
                     "paper-show`)")
    lines.append("")
    return lines
