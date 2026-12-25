"""Mirror collector dev stores into the routine's working store (only until the stores merge).

Rules, per source store (opened READ_ONLY through ATTACH, never written):
- `events`: the source's own `source` values are replaced wholesale (so re-parses carry over).
- Core tables (`prices_daily`, `securities`, `symbol_history`, `corporate_actions`): the primary
  source (market data) owns them. `prices_daily` is refreshed from PRICE_WINDOW_DAYS before the
  working store's last bar (whole table on the first sync or with full=True); the others are
  small and replaced whole. A non-primary source only adds rows the working store lacks.
- Any other table of the source (`mkt_*`, filings reference tables...) is copied whole by the
  first source that brings it (recorded in `daily_sync_tables`), except bookkeeping (`meta`, `fetch_log`), `signals` and the paper ledger (`bt_paper_*`), which belong
  to the working store.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from alphaprint.core.store import Store

CORE_TABLES = ("prices_daily", "securities", "symbol_history", "corporate_actions")
SKIP_TABLES = {"meta", "fetch_log", "signals", "daily_sync_tables"}
OWNERS = "daily_sync_tables"
PRICE_WINDOW_DAYS = 21


def _tables(store: Store, catalog: str) -> list[str]:
    rows = store.con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_catalog = ? "
        "AND table_schema = 'main' ORDER BY 1", [catalog]).fetchall()
    return [r[0] for r in rows]


def mirror(work: Store, source: Path, name: str, primary: bool, full: bool = False,
           alias: str = "src") -> dict[str, int]:
    """Copy `source` (the store of collector `name`) into `work`; rows copied per table."""
    if Path(source).resolve() == Path(work.path).resolve():
        return {}
    if not Path(source).is_file():
        raise FileNotFoundError(f"source store {source} does not exist")
    con = work.con
    con.execute("SET enable_progress_bar = false")
    con.execute(f"CREATE TABLE IF NOT EXISTS {OWNERS} (table_name VARCHAR PRIMARY KEY, "
                "source VARCHAR)")
    quoted = Path(source).as_posix().replace("'", "''")
    con.execute(f"ATTACH '{quoted}' AS {alias} (READ_ONLY)")
    copied: dict[str, int] = {}
    try:
        src_tables = _tables(work, alias)
        con.execute("BEGIN TRANSACTION")
        try:
            for table in src_tables:
                if table in SKIP_TABLES or table.startswith("bt_paper_"):
                    continue
                n = _copy_table(work, alias, table, name, primary, full)
                if n is not None:
                    copied[table] = n
            con.execute("COMMIT")
        except Exception:
            con.execute("ROLLBACK")
            raise
    finally:
        con.execute(f"DETACH {alias}")
    return copied


def _count(work: Store, sql: str, params: list | None = None) -> int:
    return int(work.con.execute(sql, params or []).fetchall()[0][0] or 0)


def _copy_table(work: Store, alias: str, table: str, name: str, primary: bool,
                full: bool) -> int | None:
    con = work.con
    src = f"{alias}.main.{table}"
    if table == "events":
        sources = [r[0] for r in con.execute(f"SELECT DISTINCT source FROM {src}").fetchall()]
        if not sources:
            return 0
        marks = ", ".join("?" * len(sources))
        con.execute(f"DELETE FROM events WHERE source IN ({marks})", sources)
        # Another source may already hold an event_id (should not happen); keep the existing row.
        con.execute(f"INSERT OR IGNORE INTO events BY NAME SELECT * FROM {src}")
        return _count(work, f"SELECT count(*) FROM {src}")
    if table in CORE_TABLES:
        if not primary:
            before = _count(work, f"SELECT count(*) FROM {table}")
            con.execute(f"INSERT OR IGNORE INTO {table} BY NAME SELECT * FROM {src}")
            return _count(work, f"SELECT count(*) FROM {table}") - before
        if table == "prices_daily" and not full:
            last = con.execute("SELECT max(trade_date) FROM prices_daily").fetchall()[0][0]
            if last is not None:
                since = last - timedelta(days=PRICE_WINDOW_DAYS)
                con.execute("DELETE FROM prices_daily WHERE trade_date >= ?", [since])
                con.execute(f"INSERT OR REPLACE INTO prices_daily BY NAME SELECT * FROM {src} "
                            "WHERE trade_date >= ?", [since])
                return _count(work, f"SELECT count(*) FROM {src} WHERE trade_date >= ?",
                              [since])
        con.execute(f"DELETE FROM {table}")
        con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM {src}")
        return _count(work, f"SELECT count(*) FROM {table}")
    owner = con.execute(f"SELECT source FROM {OWNERS} WHERE table_name = ?",
                        [table]).fetchall()
    if owner and owner[0][0] != name:
        return None
    if not owner:
        con.execute(f"INSERT INTO {OWNERS} VALUES (?, ?)", [table, name])
    con.execute(f"CREATE OR REPLACE TABLE main.{table} AS SELECT * FROM {src}")
    return _count(work, f"SELECT count(*) FROM main.{table}")
