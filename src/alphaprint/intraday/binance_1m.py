"""Crypto 1-minute spot bars from the public Binance bulk archive (data.binance.vision).

Finished months come as one zip per month; the current month as one zip per day. The API host
(api.binance.com) is sinkholed by Indian ISPs and is not used. Raw zips are kept under
data/raw/intraday_binance_1m and re-read from disk on a re-run.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import date, timedelta

import duckdb
import pandas as pd

from alphaprint.crypto.rawio import RawFetcher, unzip_single
from alphaprint.intraday import store

ARCHIVE = "https://data.binance.vision/data/spot"
SOURCE = "intraday_binance_1m"
_COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume",
         "trades", "taker_base", "taker_quote", "ignore"]


def pair(coin: str) -> str:
    return f"{coin}USDT"


def monthly_url(coin: str, year: int, month: int) -> str:
    p = pair(coin)
    return f"{ARCHIVE}/monthly/klines/{p}/1m/{p}-1m-{year:04d}-{month:02d}.zip"


def daily_url(coin: str, day: date) -> str:
    p = pair(coin)
    return f"{ARCHIVE}/daily/klines/{p}/1m/{p}-1m-{day:%Y-%m-%d}.zip"


def parse_csv(content: bytes) -> pd.DataFrame:
    """One archive CSV -> ts/open/high/low/close/volume. Epochs are milliseconds, except spot
    files from 2025 on (microseconds). Some files carry a header row."""
    raw = pd.read_csv(io.BytesIO(content), header=None, names=_COLS, usecols=range(6),
                      dtype=str)
    raw = raw[raw["open_time"].str.isdigit()]
    t = raw["open_time"].astype("int64")
    t = t.where(t < 10**14, t // 1000)
    out = pd.DataFrame({"ts": pd.to_datetime(t, unit="ms", utc=True)})
    for c in ("open", "high", "low", "close", "volume"):
        out[c] = pd.to_numeric(raw[c], errors="coerce").to_numpy()
    return out.dropna().reset_index(drop=True)


def months(start: date, end: date) -> list[tuple[int, int]]:
    """(year, month) of every whole month from start's month to the month before end's."""
    out, y, m = [], start.year, start.month
    while (y, m) < (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def collect(con: duckdb.DuckDBPyConnection, coins: list[str], start: date, end: date,
            fetcher: RawFetcher | None = None, log: Callable[[str], None] = print) -> int:
    """Load 1-minute bars for [start, end) (end exclusive; end is normally today, UTC)."""
    rf = fetcher or RawFetcher(None)
    total = 0
    for coin in coins:
        n_coin = 0
        daily_from: list[date] = []
        for y, m in months(start, end):
            got = rf.get(SOURCE, f"{pair(coin)}-1m-{y:04d}-{m:02d}", monthly_url(coin, y, m),
                         "zip", reuse=True)
            if got.content is None:
                # before the pair was listed, or a just-finished month not yet published
                if (end - date(y, m, 1)).days < 40:
                    daily_from.append(max(start, date(y, m, 1)))
                continue
            n_coin += store.upsert_bars(con, parse_csv(unzip_single(got.content)), "crypto",
                                        coin, "1m", "binance_archive")
        day = min([max(start, date(end.year, end.month, 1)), *daily_from])
        while day < end:
            if day >= date(end.year, end.month, 1) or any(day >= d for d in daily_from):
                got = rf.get(SOURCE, f"{pair(coin)}-1m-{day:%Y-%m-%d}", daily_url(coin, day),
                             "zip", reuse=True)
                if got.content is not None:
                    n_coin += store.upsert_bars(con, parse_csv(unzip_single(got.content)),
                                                "crypto", coin, "1m", "binance_archive")
            day += timedelta(days=1)
        log(f"{coin}: {n_coin:,} bars")
        total += n_coin
    return total
