"""Indian intraday bars from Yahoo Finance's public chart endpoint.

Free depth (checked 30 Dec 2026): 1-minute bars for about the last 30 days, at most 7 days per
request; 5-minute bars for about the last 60 days. Requests are paced at one a second, and every
response is kept raw under data/raw/intraday_yahoo. NSE itself is not scraped for bars.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from urllib.parse import quote

import duckdb
import pandas as pd

from alphaprint.core.http import Fetcher, FetchError
from alphaprint.core.timeutil import now_ist
from alphaprint.crypto.rawio import RawFetcher
from alphaprint.intraday import config, store

CHART = "https://query1.finance.yahoo.com/v8/finance/chart/"
SOURCE = "intraday_yahoo"
INTERVAL_MIN = {"1m": 1, "5m": 5}


def make_fetcher() -> Fetcher:
    return Fetcher(default_interval=1.0, timeout=30.0, retries=3,
                   intervals={"query1.finance.yahoo.com": 1.0})


def ticker(symbol: str) -> str:
    return f"{symbol}.NS"


def chart_url(symbol: str) -> str:
    return CHART + quote(ticker(symbol), safe="")


def parse_chart(content: bytes, interval: str, now: datetime | None = None) -> pd.DataFrame:
    """Chart JSON -> bars inside NSE hours that had closed by `now`, ts = bar start (UTC)."""
    data = json.loads(content)["chart"]
    if data.get("error") or not data.get("result"):
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    res = data["result"][0]
    stamps = res.get("timestamp") or []
    q = res["indicators"]["quote"][0]
    df = pd.DataFrame({"ts": pd.to_datetime(stamps, unit="s", utc=True),
                       **{c: q.get(c, [None] * len(stamps))
                          for c in ("open", "high", "low", "close", "volume")}})
    df = df.dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0.0).astype(float)
    local = df["ts"].dt.tz_convert(config.INDIA.tz)
    mod = local.dt.hour * 60 + local.dt.minute
    df = df[(mod >= config.INDIA.open_min) & (mod < config.INDIA.close_min)]
    cutoff = pd.Timestamp(now or datetime.now(UTC)) - timedelta(minutes=INTERVAL_MIN[interval])
    df = df[df["ts"] <= cutoff]
    return df.drop_duplicates("ts", keep="last").sort_values("ts").reset_index(drop=True)


def fetch(rf: RawFetcher, symbol: str, interval: str, start: datetime,
          end: datetime) -> pd.DataFrame:
    p1, p2 = int(start.timestamp()), int(end.timestamp())
    got = rf.get(SOURCE, f"{symbol}_{interval}_{p1}_{p2}", chart_url(symbol), "json",
                 params={"interval": interval, "period1": p1, "period2": p2})
    if got.content is None:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    return parse_chart(got.content, interval)


def windows(end: datetime, days: int, chunk_days: int) -> list[tuple[datetime, datetime]]:
    """Back-to-back request windows covering `days` up to `end`, newest last."""
    out, hi = [], end
    lo_limit = end - timedelta(days=days)
    while hi > lo_limit:
        lo = max(lo_limit, hi - timedelta(days=chunk_days))
        out.append((lo, hi))
        hi = lo
    return out[::-1]


def collect(con: duckdb.DuckDBPyConnection, symbols: list[str], plan: dict[str, int],
            rf: RawFetcher | None = None, log: Callable[[str], None] = print) -> dict[str, int]:
    """plan maps interval -> days back, e.g. {"5m": 59, "1m": 29} for the first history pull or
    {"1m": 7} for the nightly archive. Returns bars stored per interval."""
    rf = rf or RawFetcher(None, make_fetcher())
    end = now_ist()
    counts = {iv: 0 for iv in plan}
    failed: list[str] = []
    for i, sym in enumerate(symbols, 1):
        for iv, days in plan.items():
            chunk = 7 if iv == "1m" else 59
            for lo, hi in windows(end, days, chunk):
                try:
                    df = fetch(rf, sym, iv, lo, hi)
                except FetchError as exc:
                    failed.append(f"{sym} {iv}: {exc}"[:120])
                    continue
                counts[iv] += store.upsert_bars(con, df, "india", sym, iv, "yahoo")
        if i % 25 == 0:
            log(f"{i}/{len(symbols)} symbols, " + ", ".join(f"{k} {v:,}" for k, v in
                                                            counts.items()))
    for f in failed[:20]:
        log(f"failed: {f}")
    if len(failed) > 20:
        log(f"... and {len(failed) - 20} more failures")
    return counts
