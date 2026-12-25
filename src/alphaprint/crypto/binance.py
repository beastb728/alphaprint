"""Binance collectors: spot daily klines and USD-M / COIN-M futures history. All keyless.

Sources
- Spot klines: `https://data-api.binance.vision/api/v3/klines` (the keyless market-data host;
  6,000 request-weight a minute, klines cost 2). Delisted pairs (LUNA, MATIC) are still served.
- Futures: the public bulk archive `https://data.binance.vision/data/futures/...` (monthly and
  daily zip files): funding-rate history (monthly only), premium-index daily klines, quarterly
  contract daily klines (for the annualised basis) and the daily `metrics` files (open interest
  every 5 minutes). The futures JSON API (fapi.binance.com) is not used: Indian ISPs sinkhole
  *.binance.com and we do not route around the block. The archive is the preferred bulk source
  anyway.

Point-in-time rule: a candle is usable only from its close_time. Candles that have not closed
when fetched are dropped, never stored.
"""

from __future__ import annotations

import csv
import io
import json
import re
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta

import pandas as pd

from alphaprint.core.store import Store
from alphaprint.core.timeutil import require_aware
from alphaprint.crypto import tables
from alphaprint.crypto.rawio import RawFetcher, unzip_single
from alphaprint.crypto.universe import spot_symbol

SPOT_API = "https://data-api.binance.vision/api/v3/klines"
ARCHIVE = "https://data.binance.vision"
LISTING = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
SRC_SPOT = "binance_spot_api"
SRC_ARCHIVE = "binance_archive"
SRC_LISTING = "binance_archive_listing"
HISTORY_START = date(2020, 1, 1)
DAY = timedelta(days=1)

_KLINE_FIELDS = [
    "open_time", "open", "high", "low", "close", "volume", "close_time", "quote_volume",
    "trades", "taker_buy_base", "taker_buy_quote", "ignore",
]
_CONTRACT_RE = re.compile(r"^([A-Z0-9]+?)(USDT|USD)_(\d{6})$")


class BinanceAPIError(ValueError):
    """An error payload such as {"code": -1121, "msg": "Invalid symbol."}."""


# --------------------------------------------------------------------------------------------
# Parsers (pure: bytes in, DataFrame out; unit-tested on recorded samples)
# --------------------------------------------------------------------------------------------
def _epoch_to_utc(values: Iterable) -> pd.Series:
    """Binance epochs: milliseconds, except spot archive files from 2025 on (microseconds)."""
    s = pd.Series([int(float(v)) for v in values], dtype="int64")
    us = s > 10**14
    ms = s.where(~us, s // 1000)
    return pd.to_datetime(ms, unit="ms", utc=True)


def _frame_from_kline_rows(rows: list[list]) -> pd.DataFrame:
    if not rows:
        return pd.DataFrame(columns=_KLINE_FIELDS)
    df = pd.DataFrame([r[:12] for r in rows], columns=_KLINE_FIELDS[: len(rows[0][:12])])
    df["open_time"] = _epoch_to_utc(df["open_time"])
    df["close_time"] = _epoch_to_utc(df["close_time"])
    for c in ("open", "high", "low", "close", "volume", "quote_volume", "taker_buy_base",
              "taker_buy_quote"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df["trades"] = pd.to_numeric(df["trades"], errors="coerce").astype("Int64")
    return df.drop(columns=["ignore"], errors="ignore")


def parse_klines_json(content: bytes) -> pd.DataFrame:
    """Rows of `/api/v3/klines` as a typed frame (UTC timestamps)."""
    data = json.loads(content)
    if isinstance(data, dict):
        raise BinanceAPIError(f"binance error: {data}")
    return _frame_from_kline_rows(data)


def _csv_rows(content: bytes) -> list[list[str]]:
    text = content.decode("utf-8", errors="replace")
    rows = [r for r in csv.reader(io.StringIO(text)) if r and r[0].strip()]
    if rows and not rows[0][0].strip().lstrip("-").replace(".", "").isdigit():
        rows = rows[1:]  # header row (archive files from 2022 on carry one)
    return rows


def parse_kline_csv(content: bytes) -> pd.DataFrame:
    """An archive klines CSV (spot, futures or premium index), with or without header."""
    return _frame_from_kline_rows(_csv_rows(content))


def parse_funding_csv(content: bytes) -> pd.DataFrame:
    """Archive fundingRate CSV: calc_time, funding_interval_hours, last_funding_rate."""
    rows = _csv_rows(content)
    if not rows:
        return pd.DataFrame(columns=["funding_time", "interval_hours", "rate"])
    df = pd.DataFrame(rows, columns=["calc_time", "interval_hours", "rate"][: len(rows[0])])
    out = pd.DataFrame({
        "funding_time": _epoch_to_utc(df["calc_time"]),
        "interval_hours": pd.to_numeric(df.get("interval_hours", 8), errors="coerce"),
        "rate": pd.to_numeric(df["rate"], errors="coerce"),
    })
    return out.dropna(subset=["rate"])


def parse_metrics_csv(content: bytes) -> pd.DataFrame:
    """One day's `metrics` file (5-minute snapshots) reduced to one row: the last snapshot of
    the day (its time is the point-in-time stamp) plus the day's mean open interest."""
    text = content.decode("utf-8", errors="replace")
    df = pd.read_csv(io.StringIO(text))
    if df.empty or "create_time" not in df.columns:
        return pd.DataFrame(columns=tables.OI_COLUMNS)
    df["ts"] = pd.to_datetime(df["create_time"], utc=True)
    df = df.sort_values("ts").drop_duplicates("ts", keep="last")
    last = df.iloc[-1]
    oi = pd.to_numeric(df["sum_open_interest"], errors="coerce")
    row = {
        "symbol": str(last["symbol"]),
        "day": last["ts"].date(),
        "ts": last["ts"],
        "oi_base": float(last["sum_open_interest"]),
        "oi_value": float(last["sum_open_interest_value"]),
        "oi_base_mean": float(oi.mean()),
        "toptrader_ls_accounts": float(last.get("count_toptrader_long_short_ratio", "nan")),
        "toptrader_ls_positions": float(last.get("sum_toptrader_long_short_ratio", "nan")),
        "ls_accounts": float(last.get("count_long_short_ratio", "nan")),
        "taker_ls_volume": float(last.get("sum_taker_long_short_vol_ratio", "nan")),
        "snapshots": len(df),
    }
    return pd.DataFrame([row])


def parse_listing_xml(content: bytes) -> tuple[list[str], list[str], str | None]:
    """An S3 bucket listing page: (keys, common prefixes, next marker or None)."""
    root = ET.fromstring(content)
    ns = {"s3": root.tag.split("}")[0].strip("{")} if root.tag.startswith("{") else {}
    p = "s3:" if ns else ""
    keys = [e.text or "" for e in root.findall(f"{p}Contents/{p}Key", ns)]
    prefixes = [e.text or "" for e in root.findall(f"{p}CommonPrefixes/{p}Prefix", ns)]
    truncated = (root.findtext(f"{p}IsTruncated", default="false", namespaces=ns) == "true")
    nxt = root.findtext(f"{p}NextMarker", default=None, namespaces=ns)
    if truncated and not nxt:
        nxt = keys[-1] if keys else (prefixes[-1] if prefixes else None)
    return keys, prefixes, (nxt if truncated else None)


def contract_expiry(symbol: str) -> datetime | None:
    """Binance quarterly contracts expire at 08:00 UTC on the date in their suffix."""
    m = _CONTRACT_RE.match(symbol)
    if not m:
        return None
    d = datetime.strptime(m.group(3), "%y%m%d")
    return datetime(d.year, d.month, d.day, 8, 0, tzinfo=UTC)


def closed_only(df: pd.DataFrame, fetched_at: datetime) -> pd.DataFrame:
    """Drop candles that had not closed when fetched (the point-in-time rule)."""
    require_aware(fetched_at, "fetched_at")
    if df.empty:
        return df
    return df[df["close_time"] <= pd.Timestamp(fetched_at)].copy()


def _month_key_date(key: str) -> date | None:
    m = re.search(r"-(\d{4})-(\d{2})(?:-(\d{2}))?\.zip$", key)
    if not m:
        return None
    return date(int(m.group(1)), int(m.group(2)), int(m.group(3) or 1))


def _next_month(d: date) -> date:
    return date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def _months(start: date, end: date) -> list[date]:
    out, m = [], start.replace(day=1)
    while m <= end:
        out.append(m)
        m = _next_month(m)
    return out


def _is_complete(key: str, today: date) -> bool:
    """An archive file is immutable once its month (or day) is over."""
    d = _month_key_date(key)
    if d is None:
        return False
    if re.search(r"-\d{4}-\d{2}-\d{2}\.zip$", key):
        return d < today
    return _next_month(d) <= today


# --------------------------------------------------------------------------------------------
# Collector
# --------------------------------------------------------------------------------------------
class BinanceCollector:
    def __init__(self, store: Store, raw: RawFetcher, log: Callable[[str], None] = print):
        self.store = store
        self.raw = raw
        self.log = log
        tables.ensure_tables(store)

    # -- spot ----------------------------------------------------------------------------------
    def spot_klines(self, asset: str, start: date = HISTORY_START,
                    end: datetime | None = None) -> int:
        """Daily spot candles from `start` through the last closed candle."""
        symbol = spot_symbol(asset)
        cursor = datetime(start.year, start.month, start.day, tzinfo=UTC)
        stop = end or datetime.now(UTC)
        written = 0
        while cursor < stop:
            start_ms = int(cursor.timestamp() * 1000)
            got = self.raw.get(SRC_SPOT, f"{symbol}_1d_{start_ms}", SPOT_API, "json",
                               params={"symbol": symbol, "interval": "1d",
                                       "startTime": start_ms, "limit": 1000})
            if got.content is None:
                break
            try:
                df = parse_klines_json(got.content)
            except ValueError as exc:
                self.log(f"  {symbol}: {exc}")
                break
            if df.empty:
                break
            last_open = df["open_time"].max()
            df = closed_only(df, got.fetched_at)
            written += self._write_klines(df, "spot", symbol, "api")
            if len(df) == 0 or last_open.to_pydatetime() + DAY >= stop:
                break
            cursor = last_open.to_pydatetime() + DAY
        return written

    def _write_klines(self, df: pd.DataFrame, market: str, symbol: str, source: str) -> int:
        if df.empty:
            return 0
        df = df.copy()
        df["venue"], df["market"], df["symbol"], df["source"] = "binance", market, symbol, source
        return tables.upsert(self.store, "cx_klines_daily", df)

    # -- archive helpers ---------------------------------------------------------------------
    def list_archive(self, prefix: str, delimiter: str | None = None) -> tuple[list[str], list[str]]:
        keys: list[str] = []
        prefixes: list[str] = []
        marker: str | None = None
        page = 0
        while True:
            params = {"prefix": prefix}
            if delimiter:
                params["delimiter"] = delimiter
            if marker:
                params["marker"] = marker
            got = self.raw.get(SRC_LISTING, f"{prefix}_{delimiter or ''}_{page}", LISTING, "xml",
                               params=params)
            if got.content is None:
                break
            k, p, marker = parse_listing_xml(got.content)
            keys += k
            prefixes += p
            page += 1
            if not marker:
                break
        return [k for k in keys if k.endswith(".zip")], prefixes

    def _archive_files(self, keys: list[str], start: date) -> Iterable[tuple[str, bytes]]:
        today = datetime.now(UTC).date()
        for key in sorted(keys):
            d = _month_key_date(key)
            if d is None:
                continue
            is_daily = bool(re.search(r"-\d{4}-\d{2}-\d{2}\.zip$", key))
            if (d if is_daily else date(d.year, d.month, 28)) < start:
                continue
            got = self.raw.get(SRC_ARCHIVE, key, f"{ARCHIVE}/{key}", "zip",
                               reuse=_is_complete(key, today))
            if got.content is None:
                continue
            yield key, unzip_single(got.content)

    def _archive_klines(self, prefix: str, market: str, symbol: str, start: date,
                        daily_tail: bool = True) -> int:
        """Monthly 1d kline files, then daily files for the month not yet archived."""
        monthly, _ = self.list_archive(f"data/futures/{prefix}/monthly/{market}/{symbol}/1d/")
        written = 0
        last_month: date | None = None
        for key, csv_bytes in self._archive_files(monthly, start):
            df = parse_kline_csv(csv_bytes)
            written += self._write_klines(df, self._market_name(prefix, market), symbol,
                                          "archive")
            last_month = max(last_month or date.min, _month_key_date(key) or date.min)
        if daily_tail:
            today = datetime.now(UTC).date()
            since = start
            if last_month is not None:
                since = max(start, _next_month(last_month))
            since = max(since, (today - timedelta(days=62)).replace(day=1))
            daily: list[str] = []
            for month in _months(since, today):
                keys, _ = self.list_archive(
                    f"data/futures/{prefix}/daily/{market}/{symbol}/1d/{symbol}-1d-{month:%Y-%m}")
                daily += keys
            for _, csv_bytes in self._archive_files(daily, since):
                written += self._write_klines(parse_kline_csv(csv_bytes),
                                              self._market_name(prefix, market), symbol,
                                              "archive")
        return written

    @staticmethod
    def _market_name(prefix: str, market: str) -> str:
        return f"{prefix}_premium" if market == "premiumIndexKlines" else prefix

    # -- futures -------------------------------------------------------------------------------
    def funding(self, asset: str, start: date = HISTORY_START) -> int:
        symbol = spot_symbol(asset)
        keys, _ = self.list_archive(f"data/futures/um/monthly/fundingRate/{symbol}/")
        written = 0
        for _, csv_bytes in self._archive_files(keys, start):
            df = parse_funding_csv(csv_bytes)
            if df.empty:
                continue
            df["venue"], df["symbol"] = "binance", symbol
            written += tables.upsert(self.store, "cx_funding", df)
        return written

    def premium_index(self, asset: str, start: date = HISTORY_START) -> int:
        return self._archive_klines("um", "premiumIndexKlines", spot_symbol(asset), start)

    def quarterly_contracts(self, asset: str) -> list[tuple[str, str]]:
        """(margin, contract) pairs listed in the archive: USD-M BTCUSDT_YYMMDD from 2021,
        COIN-M BTCUSD_YYMMDD from 2020-09."""
        out: list[tuple[str, str]] = []
        for margin, quote in (("um", "USDT"), ("cm", "USD")):
            for freq in ("monthly", "daily"):  # a new contract has daily files only
                _, prefixes = self.list_archive(
                    f"data/futures/{margin}/{freq}/klines/{asset}{quote}_", delimiter="/")
                for p in prefixes:
                    sym = p.rstrip("/").split("/")[-1]
                    if contract_expiry(sym) is not None and (margin, sym) not in out:
                        out.append((margin, sym))
        return out

    def quarterly_klines(self, asset: str, start: date = HISTORY_START) -> int:
        written = 0
        now = datetime.now(UTC)
        for margin, contract in self.quarterly_contracts(asset):
            expiry = contract_expiry(contract)
            if expiry is None or expiry.date() < start:
                continue
            live = expiry > now - timedelta(days=31)
            written += self._archive_klines(margin, "klines", contract, start, daily_tail=live)
        return written

    def open_interest(self, asset: str, start: date = date(2020, 9, 1),
                      refresh: bool = False) -> int:
        """Daily `metrics` files: one archive file per day, reduced to the day's close."""
        symbol = spot_symbol(asset)
        have: set[date] = set()
        if not refresh:
            rows = self.store.con.execute(
                "SELECT day FROM cx_open_interest WHERE venue='binance' AND symbol=?",
                [symbol]).fetchall()
            have = {r[0] for r in rows}
        keys, _ = self.list_archive(f"data/futures/um/daily/metrics/{symbol}/")
        keys = [k for k in keys if (_month_key_date(k) or date.min) not in have]
        written = 0
        batch: list[pd.DataFrame] = []
        for _, csv_bytes in self._archive_files(keys, start):
            df = parse_metrics_csv(csv_bytes)
            if not df.empty:
                batch.append(df)
            if len(batch) >= 200:
                written += self._write_oi(batch)
                batch = []
        written += self._write_oi(batch)
        return written

    def _write_oi(self, batch: list[pd.DataFrame]) -> int:
        if not batch:
            return 0
        df = pd.concat(batch, ignore_index=True)
        df["venue"] = "binance"
        return tables.upsert(self.store, "cx_open_interest", df)

    def last_open_time(self, market: str, symbol: str) -> datetime | None:
        return self.store.con.execute(
            "SELECT max(open_time) FROM cx_klines_daily WHERE venue='binance' AND market=? "
            "AND symbol=?", [market, symbol]).fetchall()[0][0]
