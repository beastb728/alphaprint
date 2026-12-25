"""Merge workstream dev stores (`data/dev/<ws>.duckdb`) into one store.

Each source is attached read-only, so merging never modifies a workstream's file. DuckDB refuses
to attach a file another process is writing; such a source is skipped and reported.

Rules per table:
- events: upsert by event_id, keeping the earliest first_public_at ever seen (as
  `Store.upsert_events`).
- prices_daily, securities, symbol_history, corporate_actions: the market-data store
  (`market.duckdb`) owns them and replaces rows by primary key; any other store only adds keys
  the target lacks, so a stale copy (signals keeps one) never overwrites fresher data.
- fetch_log: rows not already present (same source, fetch_key, fetched_at, status).
- signals: whole runs; a run_id already in the target is left alone.
- workstream tables (prefixes mkt_, fil_, cx_, bt_, sig_): copied whole from their owner's
  store (`mkt_` from market.duckdb, `fil_` from filings.duckdb, `bt_paper_` from daily.duckdb,
  other `bt_` from backtest.duckdb, ...), replacing the target's
  table. Copies found in other stores are ignored and reported.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import duckdb

from alphaprint.core.store import Store

# Owner store per table prefix. A longer prefix wins: the live paper ledger (bt_paper_*) is
# written by the daily routine, other bt_ tables by the backtest workstream.
PREFIX_OWNERS = {"mkt_": "market", "fil_": "filings", "cx_": "crypto", "bt_paper_": "daily",
                 "bt_": "backtest", "sig_": "signals"}
PREFIXES = tuple(PREFIX_OWNERS)
CORE_OWNER = "market"
REPLACE_TABLES = ("securities", "symbol_history", "prices_daily", "corporate_actions")


@dataclass
class MergeReport:
    merged: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # source -> reason
    rows: dict[str, dict[str, int]] = field(default_factory=dict)  # source -> table -> rows read
    conflicts: list[str] = field(default_factory=list)


def _tables(con: duckdb.DuckDBPyConnection, catalog: str) -> list[str]:
    return [r[0] for r in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_catalog = ? "
        "AND table_schema = 'main' ORDER BY 1", [catalog]).fetchall()]


def _count(con: duckdb.DuckDBPyConnection, table: str) -> int:
    return con.execute(f"SELECT count(*) FROM {table}").fetchall()[0][0]


def merge_stores(target: str | Path, sources: Sequence[str | Path]) -> MergeReport:
    target = Path(target).resolve()
    report = MergeReport()
    with Store(target) as store:
        con = store.con
        for i, src in enumerate(sources):
            src_path = Path(src).resolve()
            name = str(src)
            if src_path == target:
                report.skipped[name] = "is the target"
                continue
            if not src_path.exists():
                report.skipped[name] = "not found"
                continue
            alias = f"src{i}"
            try:
                con.execute(f"ATTACH '{src_path}' AS {alias} (READ_ONLY)")
            except duckdb.Error as exc:
                report.skipped[name] = f"cannot open read-only (a collector may be writing): {exc}"
                continue
            try:
                report.rows[name] = _merge_one(con, alias, name, src_path.stem, report)
                report.merged.append(name)
            finally:
                con.execute(f"DETACH {alias}")
        con.execute("CHECKPOINT")
    return report


def _merge_one(con: duckdb.DuckDBPyConnection, alias: str, name: str, stem: str,
               report: MergeReport) -> dict[str, int]:
    tables = set(_tables(con, alias))
    rows: dict[str, int] = {}
    for t in REPLACE_TABLES:
        if t in tables:
            rows[t] = _count(con, f"{alias}.{t}")
            verb = "INSERT OR REPLACE" if stem == CORE_OWNER else "INSERT OR IGNORE"
            con.execute(f"{verb} INTO main.{t} BY NAME SELECT * FROM {alias}.{t}")
    if "events" in tables:
        rows["events"] = _count(con, f"{alias}.events")
        con.execute(f"""
            INSERT INTO main.events BY NAME SELECT * FROM {alias}.events
            ON CONFLICT (event_id) DO UPDATE SET
                pit_estimated = CASE WHEN EXCLUDED.first_public_at < first_public_at
                                     THEN EXCLUDED.pit_estimated ELSE pit_estimated END,
                first_public_at = least(first_public_at, EXCLUDED.first_public_at),
                payload = EXCLUDED.payload,
                source_url = coalesce(EXCLUDED.source_url, source_url),
                isin = coalesce(EXCLUDED.isin, isin),
                symbol = coalesce(EXCLUDED.symbol, symbol)
        """)
    if "fetch_log" in tables:
        rows["fetch_log"] = _count(con, f"{alias}.fetch_log")
        con.execute(f"""
            INSERT INTO main.fetch_log BY NAME
            SELECT s.* FROM {alias}.fetch_log s
            WHERE NOT EXISTS (SELECT 1 FROM main.fetch_log t
                              WHERE t.source = s.source AND t.fetch_key = s.fetch_key
                                AND t.fetched_at = s.fetched_at AND t.status = s.status)
        """)
    if "signals" in tables:
        rows["signals"] = _count(con, f"{alias}.signals")
        con.execute(f"""
            INSERT INTO main.signals BY NAME
            SELECT * FROM {alias}.signals
            WHERE run_id NOT IN (SELECT DISTINCT run_id FROM main.signals)
        """)
    for t in sorted(tables):
        if not t.startswith(PREFIXES):
            continue
        owner = next(o for pre, o in sorted(PREFIX_OWNERS.items(), key=lambda kv: -len(kv[0]))
                     if t.startswith(pre))
        if stem != owner:
            report.conflicts.append(f"{t}: copy in {name} ignored (owner is {owner}.duckdb)")
            continue
        rows[t] = _count(con, f"{alias}.{t}")
        # Recreate from the source's own DDL so primary keys survive (collectors upsert into
        # these tables later), then copy the rows.
        ddl = con.execute("SELECT sql FROM duckdb_tables() WHERE database_name = ? "
                          "AND schema_name = 'main' AND table_name = ?", [alias, t]).fetchall()
        con.execute(f"DROP TABLE IF EXISTS main.{t}")
        con.execute(ddl[0][0])
        con.execute(f"INSERT INTO main.{t} SELECT * FROM {alias}.{t}")
    return rows
