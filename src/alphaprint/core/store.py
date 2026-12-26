"""DuckDB event store: one file holding prices, securities, corporate actions, events,
signals and the fetch log.

Point-in-time rule: `Store.events(as_of=...)` only returns events whose first_public_at is at
or before `as_of`. Signals must read events through it, never with raw SQL that skips the rule.

Locking: DuckDB allows one read-write process OR many read-only processes per file. Only the
data engine's collector runs write to the main store. Other workstreams use temporary stores
in tests, or a copy made with `Store.snapshot()` / `alphaprint snapshot`.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Iterable, Sequence
from datetime import date, datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any, Self

import duckdb
import pandas as pd

from alphaprint.core import config
from alphaprint.core.config import MARKET_OPEN
from alphaprint.core.models import Event, SignalOutput
from alphaprint.core.timeutil import at_ist, now_ist, require_aware, to_ist

SCHEMA_VERSION = 2

# Columns added after a table first shipped: (table, column, type). init_schema adds any that
# an older store lacks, so every workstream's dev store upgrades in place.
_MIGRATIONS = [
    ("signals", "asset_class", "VARCHAR DEFAULT 'in_equity'"),
]

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key VARCHAR PRIMARY KEY, value VARCHAR);

CREATE TABLE IF NOT EXISTS securities (
    isin VARCHAR PRIMARY KEY,
    symbol VARCHAR,
    name VARCHAR,
    exchange VARCHAR,
    series VARCHAR,
    bse_code VARCHAR,
    listed_on DATE,
    delisted_on DATE,
    face_value DOUBLE,
    updated_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS symbol_history (
    isin VARCHAR NOT NULL,
    exchange VARCHAR NOT NULL,
    symbol VARCHAR NOT NULL,
    valid_from DATE NOT NULL,
    valid_to DATE,
    PRIMARY KEY (isin, exchange, symbol, valid_from)
);

-- Unadjusted end-of-day bars exactly as the exchange published them.
CREATE TABLE IF NOT EXISTS prices_daily (
    exchange VARCHAR NOT NULL,
    trade_date DATE NOT NULL,
    symbol VARCHAR NOT NULL,
    series VARCHAR NOT NULL,
    isin VARCHAR,
    open DOUBLE,
    high DOUBLE,
    low DOUBLE,
    close DOUBLE,
    last DOUBLE,
    prev_close DOUBLE,
    volume BIGINT,
    turnover DOUBLE,
    trades BIGINT,
    delivery_qty BIGINT,
    delivery_pct DOUBLE,
    PRIMARY KEY (exchange, trade_date, symbol, series)
);

-- adj_factor: multiply prices dated before ex_date by this to compare with later prices.
-- A 1:5 split (face value 10 -> 2) is 0.2; a 1:1 bonus is 0.5.
CREATE TABLE IF NOT EXISTS corporate_actions (
    isin VARCHAR NOT NULL,
    symbol VARCHAR,
    ex_date DATE NOT NULL,
    action_type VARCHAR NOT NULL,
    adj_factor DOUBLE,
    amount DOUBLE,
    description VARCHAR,
    first_public_at TIMESTAMPTZ,
    source_url VARCHAR,
    PRIMARY KEY (isin, ex_date, action_type)
);

CREATE TABLE IF NOT EXISTS events (
    event_id VARCHAR PRIMARY KEY,
    source VARCHAR NOT NULL,
    event_type VARCHAR NOT NULL,
    natural_key VARCHAR NOT NULL,
    isin VARCHAR,
    symbol VARCHAR,
    exchange VARCHAR,
    event_date DATE,
    first_public_at TIMESTAMPTZ NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL,
    pit_estimated BOOLEAN NOT NULL,
    source_url VARCHAR,
    payload JSON
);

CREATE TABLE IF NOT EXISTS fetch_log (
    source VARCHAR NOT NULL,
    fetch_key VARCHAR NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL,
    status VARCHAR NOT NULL,
    rows INTEGER,
    raw_path VARCHAR,
    sha256 VARCHAR,
    error VARCHAR
);

CREATE TABLE IF NOT EXISTS signals (
    run_id VARCHAR NOT NULL,
    signal_code VARCHAR NOT NULL,
    kind VARCHAR NOT NULL,
    as_of TIMESTAMPTZ NOT NULL,
    isin VARCHAR,
    symbol VARCHAR,
    strength DOUBLE,
    hold_days INTEGER,
    expires_at TIMESTAMPTZ,
    reason VARCHAR,
    event_ids JSON,
    created_at TIMESTAMPTZ NOT NULL,
    asset_class VARCHAR DEFAULT 'in_equity'
);
"""

PRICE_COLUMNS = [
    "exchange", "trade_date", "symbol", "series", "isin", "open", "high", "low", "close",
    "last", "prev_close", "volume", "turnover", "trades", "delivery_qty", "delivery_pct",
]
EVENT_COLUMNS = [
    "event_id", "source", "event_type", "natural_key", "isin", "symbol", "exchange",
    "event_date", "first_public_at", "fetched_at", "pit_estimated", "source_url", "payload",
]
CA_COLUMNS = [
    "isin", "symbol", "ex_date", "action_type", "adj_factor", "amount", "description",
    "first_public_at", "source_url",
]
SECURITY_COLUMNS = [
    "isin", "symbol", "name", "exchange", "series", "bse_code", "listed_on", "delisted_on",
    "face_value", "updated_at",
]


def _with_columns(df: pd.DataFrame, columns: Sequence[str], required: Sequence[str]) -> pd.DataFrame:
    missing = [c for c in required if c not in df.columns]
    if missing:
        raise ValueError(f"missing required columns: {missing}")
    out = df.copy()
    for col in columns:
        if col not in out.columns:
            out[col] = None
    return out[list(columns)]


# A run of more weekdays than this with no bars, inside the loaded range, is a backfill hole
# rather than holidays (NSE's longest closure since 2020 is 2 weekdays), so weekdays fill it.
HOLE_WEEKDAYS = 5


def _weekdays(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


class Store:
    def __init__(self, path: str | Path | None = None, read_only: bool = False):
        self.path = Path(path) if path else config.STORE_PATH
        self.read_only = read_only
        if not read_only:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(self.path), read_only=read_only)
        self.con.execute("SET TimeZone = 'Asia/Kolkata'")
        self.con.execute(f"SET memory_limit = '{config.DUCKDB_MEMORY}'")
        if not read_only:
            self.init_schema()

    # -- lifecycle ---------------------------------------------------------------------------
    def init_schema(self) -> None:
        self.con.execute(_SCHEMA)
        for table, column, coltype in _MIGRATIONS:
            self.con.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {coltype}")
        self.con.execute(
            "INSERT OR REPLACE INTO meta VALUES ('schema_version', ?)", [str(SCHEMA_VERSION)]
        )

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def snapshot(self, dest: str | Path) -> Path:
        """Copy the store file so another process can read it without the write lock.
        Open the source with read_only=True (as `alphaprint snapshot` does) so the copy never writes
        to another workstream's file. DuckDB refuses even a read-only open while a collector
        holds the file, so snapshot between runs."""
        dest = Path(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not self.read_only:
            self.con.execute("CHECKPOINT")
        shutil.copy2(self.path, dest)
        return dest

    def counts(self) -> dict[str, int]:
        tables = ["securities", "prices_daily", "corporate_actions", "events", "signals",
                  "fetch_log"]
        return {t: self._scalar(f"SELECT count(*) FROM {t}") for t in tables}

    def _scalar(self, sql: str, params: Sequence[Any] | None = None) -> Any:
        """First column of the first row. Always drains the result with fetchall(): on duckdb
        2.0.x a half-read result (fetchone) blocks the connection's next write."""
        rows = self.con.execute(sql, params or []).fetchall()
        return rows[0][0] if rows else None

    # -- events ------------------------------------------------------------------------------
    def upsert_events(self, events: Iterable[Event]) -> int:
        """Insert events; on a repeat, keep the earliest first_public_at ever seen."""
        rows = [
            {
                "event_id": e.event_id,
                "source": e.source,
                "event_type": e.event_type.value,
                "natural_key": e.natural_key,
                "isin": e.isin,
                "symbol": e.symbol,
                "exchange": e.exchange,
                "event_date": e.event_date,
                "first_public_at": e.first_public_at,
                "fetched_at": e.fetched_at,
                "pit_estimated": e.pit_estimated,
                "source_url": e.source_url,
                "payload": json.dumps(e.payload, default=str, sort_keys=True),
            }
            for e in events
        ]
        if not rows:
            return 0
        df = pd.DataFrame(rows, columns=EVENT_COLUMNS)
        df["first_public_at"] = pd.to_datetime(df["first_public_at"], utc=True)
        df["fetched_at"] = pd.to_datetime(df["fetched_at"], utc=True)
        df = df.sort_values("first_public_at").drop_duplicates("event_id", keep="first")
        self.con.register("_new_events", df)
        try:
            self.con.execute(
                """
                INSERT INTO events BY NAME
                SELECT * REPLACE (payload::JSON AS payload) FROM _new_events
                ON CONFLICT (event_id) DO UPDATE SET
                    pit_estimated = CASE WHEN EXCLUDED.first_public_at < first_public_at
                                         THEN EXCLUDED.pit_estimated ELSE pit_estimated END,
                    first_public_at = least(first_public_at, EXCLUDED.first_public_at),
                    payload = EXCLUDED.payload,
                    source_url = coalesce(EXCLUDED.source_url, source_url),
                    isin = coalesce(EXCLUDED.isin, isin),
                    symbol = coalesce(EXCLUDED.symbol, symbol)
                """
            )
        finally:
            self.con.unregister("_new_events")
        return len(df)

    def events(
        self,
        as_of: datetime,
        types: Sequence[str] | None = None,
        since: datetime | None = None,
        isins: Sequence[str] | None = None,
        symbols: Sequence[str] | None = None,
        sources: Sequence[str] | None = None,
        drop_payload_keys: Sequence[str] = (),
    ) -> pd.DataFrame:
        """Events public at or before `as_of` (and after `since`, if given), oldest first.
        The payload column holds dicts, without `drop_payload_keys` (for example the bulky
        `raw` copy of the source record, which signals never read)."""
        require_aware(as_of, "as_of")
        where = ["first_public_at <= ?"]
        params: list[Any] = [as_of]
        if since is not None:
            where.append("first_public_at > ?")
            params.append(require_aware(since, "since"))
        for col, values in (("event_type", types), ("isin", isins), ("symbol", symbols),
                            ("source", sources)):
            if values:
                where.append(f"{col} IN (SELECT unnest(?::VARCHAR[]))")
                params.append([str(v) for v in values])
        df = self.con.execute(
            f"SELECT * FROM events WHERE {' AND '.join(where)} ORDER BY first_public_at, event_id",
            params,
        ).df()
        if not df.empty:
            drop = tuple(drop_payload_keys)

            def parse(p: Any) -> Any:
                d = json.loads(p) if isinstance(p, str) else p
                if drop and isinstance(d, dict):
                    for k in drop:
                        d.pop(k, None)
                return d

            df["payload"] = df["payload"].map(parse)
        return df

    def identifier_pairs(self, as_of: datetime) -> list[tuple[str, str]]:
        """Distinct (isin, symbol) pairs on events public at or before `as_of`, ordered by each
        pair's first event (first_public_at, event_id). Same order as reading `events()` and
        dropping duplicates, without loading every payload into memory."""
        require_aware(as_of, "as_of")
        rows = self.con.execute(
            """
            SELECT isin, symbol FROM (
                SELECT isin, symbol, first_public_at, event_id,
                       row_number() OVER (PARTITION BY isin, symbol
                                          ORDER BY first_public_at, event_id) AS rn
                FROM events
                WHERE first_public_at <= ? AND isin IS NOT NULL AND symbol IS NOT NULL
            ) WHERE rn = 1 ORDER BY first_public_at, event_id
            """,
            [as_of],
        ).fetchall()
        return [(i, s) for i, s in rows]

    # -- prices, securities, corporate actions ------------------------------------------------
    def upsert_prices(self, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        data = _with_columns(df, PRICE_COLUMNS, ["exchange", "trade_date", "symbol", "series",
                                                 "close"])
        data = data.drop_duplicates(["exchange", "trade_date", "symbol", "series"], keep="last")
        self.con.register("_new_prices", data)
        try:
            self.con.execute("INSERT OR REPLACE INTO prices_daily BY NAME SELECT * FROM _new_prices")
        finally:
            self.con.unregister("_new_prices")
        return len(data)

    def upsert_securities(self, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        data = _with_columns(df, SECURITY_COLUMNS, ["isin"]).drop_duplicates("isin", keep="last")
        if data["updated_at"].isna().all():
            data["updated_at"] = now_ist()
        self.con.register("_new_secs", data)
        try:
            self.con.execute("INSERT OR REPLACE INTO securities BY NAME SELECT * FROM _new_secs")
        finally:
            self.con.unregister("_new_secs")
        return len(data)

    def upsert_corporate_actions(self, df: pd.DataFrame) -> int:
        if df.empty:
            return 0
        data = _with_columns(df, CA_COLUMNS, ["isin", "ex_date", "action_type"])
        data = data.drop_duplicates(["isin", "ex_date", "action_type"], keep="last")
        self.con.register("_new_ca", data)
        try:
            self.con.execute(
                "INSERT OR REPLACE INTO corporate_actions BY NAME SELECT * FROM _new_ca"
            )
        finally:
            self.con.unregister("_new_ca")
        return len(data)

    def prices(
        self,
        start: date,
        end: date,
        isins: Sequence[str] | None = None,
        symbols: Sequence[str] | None = None,
        exchange: str = "NSE",
        series: Sequence[str] | None = None,
        adjusted: bool = False,
    ) -> pd.DataFrame:
        """Daily bars between start and end inclusive. adjusted=True rescales prices (and
        volume) for splits and bonuses so the series is continuous."""
        where = ["p.exchange = ?", "p.trade_date BETWEEN ? AND ?"]
        params: list[Any] = [exchange, start, end]
        for col, values in (("p.isin", isins), ("p.symbol", symbols), ("p.series", series)):
            if values:
                where.append(f"{col} IN (SELECT unnest(?::VARCHAR[]))")
                params.append(list(values))
        cond = " AND ".join(where)
        if not adjusted:
            sql = f"SELECT p.* FROM prices_daily p WHERE {cond} ORDER BY p.trade_date, p.symbol"
            return self.con.execute(sql, params).df()
        sql = f"""
            WITH base AS (SELECT p.* FROM prices_daily p WHERE {cond}),
            f AS (
                SELECT b.exchange, b.trade_date, b.symbol, b.series,
                       coalesce(product(ca.adj_factor), 1.0) AS adj
                FROM base b
                LEFT JOIN corporate_actions ca
                  ON ca.isin = b.isin AND ca.ex_date > b.trade_date AND ca.adj_factor IS NOT NULL
                GROUP BY ALL
            )
            SELECT b.* REPLACE (
                       b.open * f.adj AS open, b.high * f.adj AS high, b.low * f.adj AS low,
                       b.close * f.adj AS close, b.last * f.adj AS last,
                       b.prev_close * f.adj AS prev_close,
                       CAST(round(b.volume / f.adj) AS BIGINT) AS volume,
                       CAST(round(b.delivery_qty / f.adj) AS BIGINT) AS delivery_qty),
                   f.adj AS adj_factor
            FROM base b JOIN f USING (exchange, trade_date, symbol, series)
            ORDER BY b.trade_date, b.symbol
        """
        return self.con.execute(sql, params).df()

    # -- calendar ----------------------------------------------------------------------------
    def trading_days(self, start: date, end: date, exchange: str = "NSE") -> list[date]:
        """Trading sessions between start and end inclusive.

        Inside the range of loaded prices these are the dates with bars (weekend special
        sessions included). Where no bars are loaded (before the first, after the last, or a
        hole of more than HOLE_WEEKDAYS weekdays left by a partial backfill), weekdays stand in,
        minus the exchange holidays in `mkt_holidays` when the market-data workstream has
        loaded that table."""
        known = sorted({r[0] for r in self.con.execute(
            "SELECT DISTINCT trade_date FROM prices_daily WHERE exchange = ? "
            "AND trade_date BETWEEN ? AND ?", [exchange, start, end]).fetchall()})
        bounds = self.con.execute(
            "SELECT min(trade_date), max(trade_date) FROM prices_daily WHERE exchange = ?",
            [exchange]).fetchall()
        first, last = bounds[0] if bounds else (None, None)
        holidays = self._holidays(start, end) if exchange == "NSE" else set()
        weekdays = [d for d in _weekdays(start, end) if d not in holidays]
        if first is None:
            return weekdays
        # Hole detection needs the bars just outside [start, end] too.
        edges = self.con.execute(
            "SELECT (SELECT max(trade_date) FROM prices_daily WHERE exchange = ? "
            "        AND trade_date < ?), "
            "       (SELECT min(trade_date) FROM prices_daily WHERE exchange = ? "
            "        AND trade_date > ?)", [exchange, start, exchange, end]).fetchall()[0]
        anchors = [d for d in (edges[0], *known, edges[1]) if d is not None]
        filled: set[date] = set(known)
        filled.update(d for d in weekdays if d < first or d > last)
        for prev, nxt in pairwise(anchors):
            if len(_weekdays(prev + timedelta(days=1), nxt - timedelta(days=1))) > HOLE_WEEKDAYS:
                filled.update(d for d in weekdays if prev < d < nxt)
        return sorted(filled)

    def _holidays(self, start: date, end: date) -> set[date]:
        exists = self.con.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = 'mkt_holidays'"
        ).fetchall()[0][0]
        if not exists:
            return set()
        return {r[0] for r in self.con.execute(
            "SELECT holiday FROM mkt_holidays WHERE holiday BETWEEN ? AND ?",
            [start, end]).fetchall()}

    def next_open(self, ts: datetime, exchange: str = "NSE") -> datetime | None:
        """The first market open strictly after `ts`: the fill time for information public
        at `ts`. Before 09:15 on a trading day that is the same day's open."""
        t = to_ist(ts)
        d = t.date()
        for day in self.trading_days(d, d + timedelta(days=20), exchange):
            if day == d and t.time() < MARKET_OPEN:
                return at_ist(day, MARKET_OPEN)
            if day > d:
                return at_ist(day, MARKET_OPEN)
        return None

    # -- fetch log ---------------------------------------------------------------------------
    def log_fetch(self, source: str, fetch_key: str, status: str, rows: int | None = None,
                  raw_path: str | Path | None = None, sha256: str | None = None,
                  error: str | None = None, fetched_at: datetime | None = None) -> None:
        self.con.execute(
            "INSERT INTO fetch_log VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [source, fetch_key, fetched_at or now_ist(), status, rows,
             str(raw_path) if raw_path else None, sha256, error],
        )

    def last_fetch(self, source: str, fetch_key: str | None = None,
                   status: str = "ok") -> datetime | None:
        sql = "SELECT max(fetched_at) FROM fetch_log WHERE source = ? AND status = ?"
        params: list[Any] = [source, status]
        if fetch_key is not None:
            sql += " AND fetch_key = ?"
            params.append(fetch_key)
        return self._scalar(sql, params)

    # -- signals -----------------------------------------------------------------------------
    def write_signals(self, outputs: Iterable[SignalOutput], run_id: str) -> int:
        created = now_ist()
        rows = [
            {
                "run_id": run_id, "signal_code": o.signal_code, "kind": o.kind.value,
                "as_of": o.as_of, "isin": o.isin, "symbol": o.symbol, "strength": o.strength,
                "hold_days": o.hold_days, "expires_at": o.expires_at, "reason": o.reason,
                "event_ids": json.dumps(o.event_ids), "created_at": created,
                "asset_class": o.asset_class,
            }
            for o in outputs
        ]
        if not rows:
            return 0
        df = pd.DataFrame(rows)
        for col in ("as_of", "expires_at", "created_at"):
            df[col] = pd.to_datetime(df[col], utc=True)
        self.con.register("_new_signals", df)
        try:
            self.con.execute(
                "INSERT INTO signals BY NAME "
                "SELECT * REPLACE (event_ids::JSON AS event_ids) FROM _new_signals"
            )
        finally:
            self.con.unregister("_new_signals")
        return len(df)

    def signals(self, run_id: str | None = None, codes: Sequence[str] | None = None,
                asset_classes: Sequence[str] | None = None) -> pd.DataFrame:
        """Stored signals, oldest first. Pass asset_classes=["in_equity"] in an equity backtest
        so a market-wide crypto throttle (isin None) never cuts stock exposure."""
        where, params = ["1=1"], []
        if run_id:
            where.append("run_id = ?")
            params.append(run_id)
        if codes:
            where.append("signal_code IN (SELECT unnest(?::VARCHAR[]))")
            params.append(list(codes))
        if asset_classes:
            where.append("asset_class IN (SELECT unnest(?::VARCHAR[]))")
            params.append(list(asset_classes))
        df = self.con.execute(
            f"SELECT * FROM signals WHERE {' AND '.join(where)} ORDER BY as_of", params
        ).df()
        if not df.empty:
            df["event_ids"] = df["event_ids"].map(
                lambda v: json.loads(v) if isinstance(v, str) else v)
        return df
