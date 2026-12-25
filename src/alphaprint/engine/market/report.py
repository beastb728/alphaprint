"""Coverage report for the market-data tables (used by `alphaprint engine market status` and the
status file)."""

from __future__ import annotations

from pathlib import Path

from alphaprint.core import config
from alphaprint.core.store import Store


def coverage(store_path: str | Path | None = None) -> str:
    path = Path(store_path) if store_path else config.STORE_PATH
    lines: list[str] = []
    with Store(path, read_only=True) as s:
        q = s.con.execute
        lines.append(f"store: {path}")
        lines.append("prices_daily (equities) by year: days, rows, symbols, ISINs, "
                     "rows with delivery")
        for y, days, rows, syms, isins, deliv in q(
            "SELECT year(trade_date), count(DISTINCT trade_date), count(*), "
            "count(DISTINCT symbol), count(DISTINCT isin), count(delivery_qty) "
            "FROM prices_daily WHERE series <> 'IDX' GROUP BY 1 ORDER BY 1").fetchall():
            lines.append(f"  {y}: {days:>4} days {rows:>9,} rows {syms:>6,} symbols "
                         f"{isins:>6,} ISINs {deliv:>9,} with delivery")
        for sym, first, last, n in q(
            "SELECT symbol, min(trade_date), max(trade_date), count(*) FROM prices_daily "
            "WHERE series = 'IDX' GROUP BY 1 ORDER BY 1").fetchall():
            lines.append(f"  index {sym:18} {first} .. {last} {n:>5} bars")
        lines.append("events by type and year (pit_estimated share)")
        for et, y, n, est in q(
            "SELECT event_type, year(event_date), count(*), avg(pit_estimated::INT) "
            "FROM events GROUP BY 1, 2 ORDER BY 1, 2").fetchall():
            lines.append(f"  {et:22} {y}: {n:>8,}  est={est:.0%}")
        for table in ("securities", "symbol_history", "corporate_actions"):
            n = q(f"SELECT count(*) FROM {table}").fetchall()[0][0]
            lines.append(f"{table}: {n:,} rows")
        for t, in q("SELECT table_name FROM information_schema.tables "
                    "WHERE table_name LIKE 'mkt_%' ORDER BY 1").fetchall():
            n = q(f"SELECT count(*) FROM {t}").fetchall()[0][0]
            lines.append(f"{t}: {n:,} rows")
        tables = {t for (t,) in q("SELECT table_name FROM information_schema.tables").fetchall()}
        if "mkt_surveillance_snapshot_log" in tables:
            lines.append("surveillance snapshots by list, source and year: days, avg members")
            for lst, src, y, n, avg in q(
                "SELECT list_name, source, year(effective_date), count(*), avg(members) "
                "FROM mkt_surveillance_snapshot_log GROUP BY ALL ORDER BY 1, 2, 3").fetchall():
                lines.append(f"  {lst:8} {src:9} {y}: {n:>4} days, {avg:6.0f} members")
        lines.append("surveillance_change events by list and year")
        for lst, y, n in q(
            "SELECT json_extract_string(payload, '$.list_name'), year(event_date), count(*) "
            "FROM events WHERE event_type = 'surveillance_change' GROUP BY ALL "
            "ORDER BY 1, 2").fetchall():
            lines.append(f"  {lst:8} {y}: {n:>6,}")
        if "mkt_ipo" in tables:
            lines.append("IPOs by year and board: issues, with anchor book, with investors")
            for y, b, n, book, inv in q(
                "SELECT year(issue_start), board, count(*), "
                "count(*) FILTER (WHERE anchor_parse NOT IN ('no_anchor')), "
                "count(*) FILTER (WHERE anchor_investors > 0) FROM mkt_ipo "
                "GROUP BY ALL ORDER BY 1, 2").fetchall():
                lines.append(f"  {y} {b:9}: {n:>4} issues {book:>4} anchor books {inv:>4} parsed")
            lines.append("anchor parse method: issues, median coverage, share within 10%")
            for m, n, cov, w in q(
                "SELECT regexp_replace(anchor_parse, '_(truncated|unchecked)$', ''), count(*), "
                "median(anchor_parsed_shares / nullif(anchor_shares, 0)), "
                "avg(CASE WHEN anchor_shares IS NULL THEN NULL WHEN abs(anchor_parsed_shares / "
                "anchor_shares - 1) < 0.1 THEN 1 ELSE 0 END) FROM mkt_ipo GROUP BY 1 "
                "ORDER BY 2 DESC").fetchall():
                cov_s = f"{cov:.2f}" if cov is not None else "  - "
                w_s = f"{w:.0%}" if w is not None else " - "
                lines.append(f"  {m:16} {n:>4}  coverage {cov_s}  within10% {w_s}")
        lines.append("fetch_log by source and status")
        for src, st, n in q("SELECT source, status, count(*) FROM fetch_log GROUP BY 1, 2 "
                            "ORDER BY 1, 2").fetchall():
            lines.append(f"  {src:28} {st:12} {n:>7,}")
    return "\n".join(lines)
