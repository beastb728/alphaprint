"""The intraday account's own DuckDB store. Every table is prefixed `id_`; S1's tables are never
opened here.

id_bars          market, symbol, interval ('1m'|'5m'), ts (bar start, UTC), o/h/l/c/v, source
id_daily         NSE daily close and turnover copied from the market store (prev close, liquidity)
id_skip_days     symbol, day, reason: days the gap-fade rule must skip (filings, results, actions)
id_universe      market, symbol, group ('nifty100' | 'etf' | 'liquid' | 'coin'), added_on
id_runs          one row per backtest or paper run
id_trades        every simulated trade, tagged with run_id
id_paper_trades  the live paper account's trades (evening replay)
id_paper_equity  the paper account's equity after each replayed day
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from alphaprint.core import config as core
from alphaprint.intraday import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS id_bars (
    market VARCHAR NOT NULL, symbol VARCHAR NOT NULL, interval VARCHAR NOT NULL,
    ts TIMESTAMPTZ NOT NULL, open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE, volume DOUBLE,
    source VARCHAR, PRIMARY KEY (market, symbol, interval, ts));
CREATE TABLE IF NOT EXISTS id_daily (
    symbol VARCHAR NOT NULL, trade_date DATE NOT NULL, close DOUBLE, turnover DOUBLE,
    PRIMARY KEY (symbol, trade_date));
CREATE TABLE IF NOT EXISTS id_skip_days (
    symbol VARCHAR NOT NULL, day DATE NOT NULL, reason VARCHAR NOT NULL,
    PRIMARY KEY (symbol, day, reason));
CREATE TABLE IF NOT EXISTS id_universe (
    market VARCHAR NOT NULL, symbol VARCHAR NOT NULL, grp VARCHAR NOT NULL, added_on DATE,
    PRIMARY KEY (market, symbol));
CREATE TABLE IF NOT EXISTS id_runs (
    run_id VARCHAR PRIMARY KEY, created_at TIMESTAMPTZ, kind VARCHAR, params JSON,
    summary JSON);
CREATE TABLE IF NOT EXISTS id_trades (
    run_id VARCHAR NOT NULL, rule VARCHAR NOT NULL, market VARCHAR NOT NULL,
    symbol VARCHAR NOT NULL, day DATE NOT NULL, side INTEGER NOT NULL,
    entry_ts TIMESTAMPTZ, exit_ts TIMESTAMPTZ, entry_price DOUBLE, exit_price DOUBLE,
    qty DOUBLE, fees DOUBLE, pnl DOUBLE, pnl_after_tax DOUBLE, reason VARCHAR);
CREATE TABLE IF NOT EXISTS id_paper_trades (
    rule VARCHAR NOT NULL, market VARCHAR NOT NULL, symbol VARCHAR NOT NULL, day DATE NOT NULL,
    side INTEGER NOT NULL, entry_ts TIMESTAMPTZ NOT NULL, exit_ts TIMESTAMPTZ,
    entry_price DOUBLE, exit_price DOUBLE, qty DOUBLE, fees DOUBLE, pnl DOUBLE,
    pnl_after_tax DOUBLE, reason VARCHAR, recorded_at TIMESTAMPTZ,
    PRIMARY KEY (rule, symbol, entry_ts));
CREATE TABLE IF NOT EXISTS id_paper_equity (
    market VARCHAR NOT NULL, day DATE NOT NULL, trades INTEGER, pnl DOUBLE, equity DOUBLE,
    recorded_at TIMESTAMPTZ, PRIMARY KEY (market, day));
"""


def connect(path: Path | None = None, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    p = Path(path or config.DB_PATH)
    if not read_only:
        p.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(p), read_only=read_only)
    con.execute(f"SET memory_limit='{core.DUCKDB_MEMORY}'")
    con.execute("SET TimeZone='UTC'")
    if not read_only:
        con.execute(SCHEMA)
    return con


def upsert_bars(con: duckdb.DuckDBPyConnection, df: pd.DataFrame, market: str, symbol: str,
                interval: str, source: str) -> int:
    """Insert bars (columns ts, open, high, low, close, volume; ts tz-aware). Existing bars are
    replaced, so a re-fetch of a day overwrites a partial copy."""
    if df.empty:
        return 0
    frame = df[["ts", "open", "high", "low", "close", "volume"]].copy()
    frame["ts"] = pd.to_datetime(frame["ts"], utc=True)
    frame.insert(0, "interval", interval)
    frame.insert(0, "symbol", symbol)
    frame.insert(0, "market", market)
    frame["source"] = source
    con.register("_bars", frame)
    con.execute("INSERT OR REPLACE INTO id_bars SELECT market, symbol, interval, ts, open, high, "
                "low, close, volume, source FROM _bars")
    con.unregister("_bars")
    return len(frame)


def load_bars(con: duckdb.DuckDBPyConnection, market: str, symbol: str, interval: str,
              start=None, end=None) -> pd.DataFrame:
    """Bars of one symbol, ts ascending (UTC)."""
    q = ("SELECT ts, open, high, low, close, volume FROM id_bars WHERE market=? AND symbol=? "
         "AND interval=?")
    args: list = [market, symbol, interval]
    if start is not None:
        q += " AND ts >= ?"
        args.append(pd.Timestamp(start, tz="UTC") if not hasattr(start, "tzinfo") or
                    getattr(start, "tzinfo", None) is None else start)
    if end is not None:
        q += " AND ts < ?"
        args.append(pd.Timestamp(end, tz="UTC") if getattr(end, "tzinfo", None) is None
                    else end)
    df = con.execute(q + " ORDER BY ts", args).df()
    if not df.empty:
        df["ts"] = pd.to_datetime(df["ts"], utc=True)
    return df


def symbols(con: duckdb.DuckDBPyConnection, market: str, interval: str) -> list[str]:
    rows = con.execute("SELECT DISTINCT symbol FROM id_bars WHERE market=? AND interval=? "
                       "ORDER BY symbol", [market, interval]).fetchall()
    return [r[0] for r in rows]


def resample_5m(con: duckdb.DuckDBPyConnection, market: str, start) -> int:
    """Build 5-minute bars from 1-minute bars since `start`, for buckets with no 5-minute bar
    yet (Yahoo's own 5-minute bars are kept where they exist). Only whole buckets: a bucket
    needs all five 1-minute bars."""
    before = con.execute("SELECT count(*) FROM id_bars WHERE interval='5m' AND market=?",
                         [market]).fetchone()[0]
    con.execute("""
        INSERT OR IGNORE INTO id_bars
        SELECT market, symbol, '5m', b, arg_min(open, ts), max(high), min(low),
               arg_max(close, ts), sum(volume), 'resampled_1m'
        FROM (SELECT *, time_bucket(INTERVAL 5 MINUTE, ts) AS b FROM id_bars
              WHERE market=? AND interval='1m' AND ts >= ?)
        GROUP BY market, symbol, b HAVING count(*) = 5""", [market, start])
    after = con.execute("SELECT count(*) FROM id_bars WHERE interval='5m' AND market=?",
                        [market]).fetchone()[0]
    return after - before
