"""Read-only loaders for the dashboard. Every store is opened read-only for one query batch
and closed again, so the evening run can take its write lock; while it holds the lock a
loader returns None and the page says the data is being updated."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from alphaprint.core import config
from alphaprint.dashboard.snapshot import DEFAULT_DIR as BACKTEST_DIR

REPORTS_DIR = config.PROJECT_ROOT / "reports"


class StoreBusy(Exception):
    """The store is locked by a writer (the evening run) or missing."""


def _connect(path: Path) -> duckdb.DuckDBPyConnection:
    if not Path(path).exists():
        raise StoreBusy(f"{path} does not exist yet")
    try:
        con = duckdb.connect(str(path), read_only=True)
    except (duckdb.IOException, duckdb.ConnectionException) as exc:  # a writer holds the lock
        raise StoreBusy(str(exc).splitlines()[0]) from exc
    con.execute("SET memory_limit='512MB'; SET threads=2")
    return con


def _has(con, table: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name=?",
                            [table]).fetchone()[0])


@dataclass
class Paper:
    account: str
    steps: pd.DataFrame
    cash: pd.DataFrame  # one row per trading day: equity, cash, positions, costs
    positions: pd.DataFrame  # open positions after the latest step
    fills: pd.DataFrame
    pending: pd.DataFrame  # orders of the latest step not yet filled
    nifty: pd.Series = field(default_factory=pd.Series)  # Nifty close over the same days

    @property
    def started(self) -> bool:
        return not self.steps.empty


def accounts(work_store: Path) -> list[str]:
    con = _connect(work_store)
    try:
        if not _has(con, "bt_paper_steps"):
            return []
        return [r[0] for r in con.execute(
            "SELECT DISTINCT account FROM bt_paper_steps ORDER BY account").fetchall()]
    finally:
        con.close()


def paper(work_store: Path, account: str = "default") -> Paper:
    con = _connect(work_store)
    try:
        if not _has(con, "bt_paper_steps"):
            empty = pd.DataFrame()
            return Paper(account, empty, empty, empty, empty, empty)
        q = lambda sql: con.execute(sql, [account]).df()
        steps = q("SELECT step_date, processed_through, prices_through, cash, equity, positions,"
                  " new_orders, fills FROM bt_paper_steps WHERE account=? ORDER BY step_date")
        # a re-run replaces a step's rows, so take each trade date from its latest step
        cash = q("SELECT * FROM bt_paper_cash WHERE account=? QUALIFY row_number() OVER "
                 "(PARTITION BY trade_date ORDER BY step_date DESC)=1 ORDER BY trade_date")
        positions = q("SELECT p.* FROM bt_paper_positions p WHERE p.account=? AND p.step_date="
                      "(SELECT max(step_date) FROM bt_paper_steps s WHERE s.account=p.account)"
                      " ORDER BY p.market_value DESC")
        fills = q("SELECT * FROM bt_paper_fills WHERE account=? ORDER BY trade_date DESC")
        pending = q("SELECT o.* FROM bt_paper_orders o JOIN bt_paper_steps s USING (account,"
                    " step_date) WHERE o.account=? AND o.step_date=(SELECT max(step_date) FROM"
                    " bt_paper_steps x WHERE x.account=o.account) AND o.kind IN ('entry','exit')"
                    " AND o.fill_date > s.prices_through ORDER BY o.kind, o.symbol")
        nifty = pd.Series(dtype=float)
        if not cash.empty and _has(con, "prices_daily"):
            n = con.execute("SELECT trade_date, close FROM prices_daily WHERE upper(symbol)="
                            "'NIFTY 50' AND trade_date BETWEEN ? AND ? ORDER BY trade_date",
                            [cash.trade_date.min(), cash.trade_date.max()]).df()
            if not n.empty:
                nifty = n.drop_duplicates("trade_date").set_index("trade_date")["close"]
        for df in (steps, positions, fills, pending):  # plain dates, not midnight timestamps
            for c in df.columns:
                if c.endswith(("_date", "_due", "_through", "_mark")) and len(df):
                    df[c] = pd.to_datetime(df[c]).dt.date
        return Paper(account, steps, cash, positions, fills, pending, nifty)
    finally:
        con.close()


def latest_signals(work_store: Path) -> tuple[str | None, pd.DataFrame]:
    """Signals dated on the latest as_of day of the newest daily run."""
    con = _connect(work_store)
    try:
        if not _has(con, "signals"):
            return None, pd.DataFrame()
        run = con.execute("SELECT run_id FROM signals WHERE run_id LIKE 'daily-%' "
                          "ORDER BY run_id DESC LIMIT 1").fetchone()
        if not run:
            return None, pd.DataFrame()
        df = con.execute("""
            SELECT signal_code, kind, symbol, isin, strength, hold_days,
                   (as_of AT TIME ZONE 'Asia/Kolkata') AS as_of_ist,
                   (expires_at AT TIME ZONE 'Asia/Kolkata') AS expires_ist, reason
            FROM signals WHERE run_id = ? AND (as_of AT TIME ZONE 'Asia/Kolkata')::DATE =
              (SELECT max((as_of AT TIME ZONE 'Asia/Kolkata')::DATE) FROM signals WHERE run_id=?)
            ORDER BY CASE kind WHEN 'long_entry' THEN 0 WHEN 'exit' THEN 1 ELSE 2 END,
                     signal_code, symbol""", [run[0], run[0]]).df()
        return run[0], df
    finally:
        con.close()


@dataclass
class Backtest:
    meta: dict
    equity: pd.DataFrame
    yearly: pd.DataFrame
    attribution: pd.DataFrame
    trades: pd.DataFrame


def backtest(path: Path = BACKTEST_DIR) -> Backtest | None:
    if not (path / "meta.json").exists():
        return None
    return Backtest(json.loads((path / "meta.json").read_text()),
                    pd.read_parquet(path / "equity.parquet"),
                    pd.read_parquet(path / "yearly.parquet"),
                    pd.read_parquet(path / "attribution.parquet"),
                    pd.read_parquet(path / "trades.parquet"))


def daily_reports(reports_dir: Path) -> list[Path]:
    if not reports_dir.is_dir():
        return []
    return sorted((p for p in reports_dir.glob("*.md") if re.match(r"\d{4}-\d{2}-\d{2}", p.stem)),
                  reverse=True)


def research_reports(reports_dir: Path = REPORTS_DIR) -> list[Path]:
    return sorted(reports_dir.glob("*.md")) if reports_dir.is_dir() else []


def runs(runs_file: Path, n: int = 30) -> pd.DataFrame:
    if not runs_file.exists():
        return pd.DataFrame()
    rows = [json.loads(line) for line in runs_file.read_text().splitlines() if line.strip()]
    return pd.DataFrame(rows[-n:][::-1])
