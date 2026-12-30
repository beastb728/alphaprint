"""Binance USD-M futures history from the public archive, for the Phase 2 crypto rules.

- Funding rates (monthly files): id_funding(symbol, funding_time, interval_hours, rate). The
  archive publishes a month's file only after the month ends.
- Open interest every 5 minutes (daily `metrics` files): id_oi(symbol, ts, oi). BTC and ETH
  files already saved by the crypto workstream (data/raw/binance_archive) are re-read from disk;
  the other coins are downloaded into data/raw/intraday_binance_futures.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pandas as pd

from alphaprint.core import config as core
from alphaprint.crypto.binance import parse_funding_csv
from alphaprint.crypto.rawio import RawFetcher, unzip_single
from alphaprint.intraday.binance_1m import months, pair

ARCHIVE = "https://data.binance.vision/data/futures/um"
SOURCE = "intraday_binance_futures"
METRICS_START = date(2020, 9, 1)

SCHEMA = """
CREATE TABLE IF NOT EXISTS id_funding (
    symbol VARCHAR NOT NULL, funding_time TIMESTAMPTZ NOT NULL, interval_hours DOUBLE,
    rate DOUBLE, PRIMARY KEY (symbol, funding_time));
CREATE TABLE IF NOT EXISTS id_oi (
    symbol VARCHAR NOT NULL, ts TIMESTAMPTZ NOT NULL, oi DOUBLE, PRIMARY KEY (symbol, ts));
"""


def parse_metrics_5m(content: bytes) -> pd.DataFrame:
    """A daily metrics CSV -> ts (UTC) and open interest in coins, one row per 5 minutes."""
    df = pd.read_csv(io.BytesIO(content))
    if df.empty or "create_time" not in df.columns:
        return pd.DataFrame(columns=["ts", "oi"])
    out = pd.DataFrame({"ts": pd.to_datetime(df["create_time"], utc=True),
                        "oi": pd.to_numeric(df["sum_open_interest"], errors="coerce")})
    return out.dropna().drop_duplicates("ts", keep="last").sort_values("ts")


def _insert(con: duckdb.DuckDBPyConnection, table: str, df: pd.DataFrame, cols: str) -> int:
    if df.empty:
        return 0
    con.register("_f", df)
    con.execute(f"INSERT OR REPLACE INTO {table} SELECT {cols} FROM _f")
    con.unregister("_f")
    return len(df)


def collect_funding(con: duckdb.DuckDBPyConnection, coins: list[str], start: date, end: date,
                    rf: RawFetcher | None = None, log: Callable[[str], None] = print) -> int:
    con.execute(SCHEMA)
    rf = rf or RawFetcher(None)
    total = 0
    for coin in coins:
        p, frames = pair(coin), []
        for y, m in months(start, end):
            url = f"{ARCHIVE}/monthly/fundingRate/{p}/{p}-fundingRate-{y:04d}-{m:02d}.zip"
            got = rf.get(SOURCE, f"{p}-fundingRate-{y:04d}-{m:02d}", url, "zip", reuse=True)
            if got.content is not None:
                frames.append(parse_funding_csv(unzip_single(got.content)))
        if frames:
            df = pd.concat(frames, ignore_index=True)
            df["symbol"] = coin
            n = _insert(con, "id_funding", df, "symbol, funding_time, interval_hours, rate")
            log(f"{coin} funding: {n:,} settlements")
            total += n
    return total


def _saved_metrics(coin: str) -> dict[date, Path]:
    """Metrics zips the crypto workstream already saved, by day."""
    out: dict[date, Path] = {}
    base = core.RAW_DIR / "binance_archive"
    for path in base.glob(f"*/*/*/data_futures_um_daily_metrics_{pair(coin)}_*.zip.zip"):
        try:
            out[date.fromisoformat(path.name.split("-metrics-")[1][:10])] = path
        except (IndexError, ValueError):
            continue
    return out


def collect_oi(con: duckdb.DuckDBPyConnection, coins: list[str], start: date, end: date,
               rf: RawFetcher | None = None, log: Callable[[str], None] = print) -> int:
    con.execute(SCHEMA)
    rf = rf or RawFetcher(None)
    total = 0
    for coin in coins:
        p, saved, frames, n_coin = pair(coin), _saved_metrics(coin), [], 0
        day = start
        while day < end:
            if day in saved:
                content = saved[day].read_bytes()
            else:
                url = f"{ARCHIVE}/daily/metrics/{p}/{p}-metrics-{day:%Y-%m-%d}.zip"
                got = rf.get(SOURCE, f"{p}-metrics-{day:%Y-%m-%d}", url, "zip", reuse=True)
                content = got.content
            if content is not None:
                frames.append(parse_metrics_5m(unzip_single(content)))
            if len(frames) >= 60:
                n_coin += _insert(con, "id_oi", _with_symbol(frames, coin), "symbol, ts, oi")
                frames = []
            day += timedelta(days=1)
        n_coin += _insert(con, "id_oi", _with_symbol(frames, coin), "symbol, ts, oi")
        log(f"{coin} open interest: {n_coin:,} snapshots ({len(saved)} days from saved files)")
        total += n_coin
    return total


def _with_symbol(frames: list[pd.DataFrame], coin: str) -> pd.DataFrame:
    frames = [f for f in frames if not f.empty]
    if not frames:
        return pd.DataFrame(columns=["symbol", "ts", "oi"])
    df = pd.concat(frames, ignore_index=True)
    df["symbol"] = coin
    return df
