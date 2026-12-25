"""The crypto workstream's own tables (all prefixed `cx_`) and their upsert helpers.

Point-in-time columns: every row carries the moment it became knowable. For candles that is
`close_time` (a daily Binance candle that opens 2024-01-01 00:00 UTC closes at 23:59:59.999 UTC;
nothing in it may be used before then). Funding settlements are knowable at `funding_time`,
open-interest snapshots at `ts`, option-skew estimates at `as_of`.
"""

from __future__ import annotations

from collections.abc import Sequence

import duckdb
import pandas as pd

from alphaprint.core.store import Store

DDL = """
CREATE TABLE IF NOT EXISTS cx_klines_daily (
    venue VARCHAR NOT NULL,          -- binance
    market VARCHAR NOT NULL,         -- spot | um | cm | um_premium
    symbol VARCHAR NOT NULL,         -- BTCUSDT, BTCUSDT_261225, BTCUSD_201225
    open_time TIMESTAMPTZ NOT NULL,
    close_time TIMESTAMPTZ NOT NULL, -- point-in-time stamp
    open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
    volume DOUBLE, quote_volume DOUBLE, trades BIGINT,
    taker_buy_base DOUBLE, taker_buy_quote DOUBLE,
    source VARCHAR,                  -- api | archive
    PRIMARY KEY (venue, market, symbol, open_time)
);

CREATE TABLE IF NOT EXISTS cx_funding (
    venue VARCHAR NOT NULL,          -- binance | deribit
    symbol VARCHAR NOT NULL,         -- BTCUSDT | BTC-PERPETUAL
    funding_time TIMESTAMPTZ NOT NULL,
    interval_hours DOUBLE NOT NULL,  -- hours the rate covers (8 for Binance, 1 for Deribit rows)
    rate DOUBLE NOT NULL,            -- per interval, as a fraction (0.0001 = 0.01%)
    PRIMARY KEY (venue, symbol, funding_time)
);

CREATE TABLE IF NOT EXISTS cx_open_interest (
    venue VARCHAR NOT NULL,
    symbol VARCHAR NOT NULL,
    day DATE NOT NULL,               -- UTC day
    ts TIMESTAMPTZ NOT NULL,         -- last 5-minute snapshot of the day (point-in-time stamp)
    oi_base DOUBLE,                  -- open interest in coins at ts
    oi_value DOUBLE,                 -- open interest in USDT at ts
    oi_base_mean DOUBLE,             -- mean of the day's snapshots
    toptrader_ls_accounts DOUBLE,
    toptrader_ls_positions DOUBLE,
    ls_accounts DOUBLE,
    taker_ls_volume DOUBLE,
    snapshots INTEGER,
    PRIMARY KEY (venue, symbol, day)
);

CREATE TABLE IF NOT EXISTS cx_dvol_daily (
    currency VARCHAR NOT NULL,
    open_time TIMESTAMPTZ NOT NULL,
    close_time TIMESTAMPTZ NOT NULL, -- point-in-time stamp
    open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
    PRIMARY KEY (currency, open_time)
);

CREATE TABLE IF NOT EXISTS cx_options_skew (
    currency VARCHAR NOT NULL,
    as_of TIMESTAMPTZ NOT NULL,      -- end of the sampling window: point-in-time stamp
    method VARCHAR NOT NULL,         -- book_mark (live chain) | trades_1h (archived trades)
    tenor_days DOUBLE,               -- target tenor of the estimate
    rr25 DOUBLE,                     -- IV(25-delta call) - IV(25-delta put), vol points
    iv_call25 DOUBLE,
    iv_put25 DOUBLE,
    atm_iv DOUBLE,
    n_calls INTEGER,
    n_puts INTEGER,
    underlying DOUBLE,
    PRIMARY KEY (currency, as_of, method)
);

CREATE TABLE IF NOT EXISTS cx_unlocks (
    token VARCHAR NOT NULL,
    date DATE NOT NULL,
    category VARCHAR NOT NULL,       -- team | investor | ecosystem | other
    known_since DATE NOT NULL,       -- schedule public from (point-in-time stamp)
    superseded_on DATE,              -- cancelled or moved by an announcement on this date
    amount DOUBLE,
    pct_supply DOUBLE,               -- percent of total supply
    source_url VARCHAR,
    note VARCHAR,
    PRIMARY KEY (token, date, category, known_since)
);

CREATE TABLE IF NOT EXISTS cx_market_features (
    day DATE PRIMARY KEY,            -- UTC day whose close the row describes
    available_at TIMESTAMPTZ NOT NULL,
    btc_basis_ann DOUBLE, eth_basis_ann DOUBLE,
    btc_funding_ann DOUBLE, eth_funding_ann DOUBLE,
    btc_premium DOUBLE, eth_premium DOUBLE,
    btc_rr25 DOUBLE, eth_rr25 DOUBLE,
    btc_dvol DOUBLE, eth_dvol DOUBLE,
    btc_oi_value DOUBLE, eth_oi_value DOUBLE
);
"""

KLINE_COLUMNS = [
    "venue", "market", "symbol", "open_time", "close_time", "open", "high", "low", "close",
    "volume", "quote_volume", "trades", "taker_buy_base", "taker_buy_quote", "source",
]
FUNDING_COLUMNS = ["venue", "symbol", "funding_time", "interval_hours", "rate"]
OI_COLUMNS = [
    "venue", "symbol", "day", "ts", "oi_base", "oi_value", "oi_base_mean",
    "toptrader_ls_accounts", "toptrader_ls_positions", "ls_accounts", "taker_ls_volume",
    "snapshots",
]
DVOL_COLUMNS = ["currency", "open_time", "close_time", "open", "high", "low", "close"]
SKEW_COLUMNS = [
    "currency", "as_of", "method", "tenor_days", "rr25", "iv_call25", "iv_put25", "atm_iv",
    "n_calls", "n_puts", "underlying",
]
UNLOCK_COLUMNS = [
    "token", "date", "category", "known_since", "superseded_on", "amount", "pct_supply",
    "source_url", "note",
]
FEATURE_COLUMNS = [
    "day", "available_at", "btc_basis_ann", "eth_basis_ann", "btc_funding_ann",
    "eth_funding_ann", "btc_premium", "eth_premium", "btc_rr25", "eth_rr25", "btc_dvol",
    "eth_dvol", "btc_oi_value", "eth_oi_value",
]

_KEYS = {
    "cx_klines_daily": ["venue", "market", "symbol", "open_time"],
    "cx_funding": ["venue", "symbol", "funding_time"],
    "cx_open_interest": ["venue", "symbol", "day"],
    "cx_dvol_daily": ["currency", "open_time"],
    "cx_options_skew": ["currency", "as_of", "method"],
    "cx_unlocks": ["token", "date", "category", "known_since"],
    "cx_market_features": ["day"],
}
_COLUMNS = {
    "cx_klines_daily": KLINE_COLUMNS,
    "cx_funding": FUNDING_COLUMNS,
    "cx_open_interest": OI_COLUMNS,
    "cx_dvol_daily": DVOL_COLUMNS,
    "cx_options_skew": SKEW_COLUMNS,
    "cx_unlocks": UNLOCK_COLUMNS,
    "cx_market_features": FEATURE_COLUMNS,
}


# Tables rebuilt from files on every run (the CSV, the feature builder): safe to drop and
# recreate when their columns change. Collected-data tables are never dropped.
DERIVED = ("cx_unlocks", "cx_market_features")


def ensure_tables(store: Store) -> None:
    if store.read_only:
        return
    for t in DERIVED:
        have = [r[0] for r in store.con.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = ? "
            "ORDER BY ordinal_position", [t]).fetchall()]
        if have and set(have) != set(_COLUMNS[t]):
            store.con.execute(f"DROP TABLE {t}")
    store.con.execute(DDL)


def upsert(store: Store, table: str, df: pd.DataFrame) -> int:
    """Insert or replace rows by the table's primary key. Returns rows written."""
    if df is None or df.empty:
        return 0
    cols = _COLUMNS[table]
    missing = [c for c in _KEYS[table] if c not in df.columns]
    if missing:
        raise ValueError(f"{table}: missing key columns {missing}")
    data = df.copy()
    for c in cols:
        if c not in data.columns:
            data[c] = None
    data = data[cols].drop_duplicates(_KEYS[table], keep="last")
    ensure_tables(store)
    name = f"_cx_new_{table}"
    store.con.register(name, data)
    try:
        store.con.execute(f"INSERT OR REPLACE INTO {table} BY NAME SELECT * FROM {name}")
    finally:
        store.con.unregister(name)
    return len(data)


def read(store: Store, sql: str, params: Sequence | None = None) -> pd.DataFrame:
    return store.con.execute(sql, list(params or [])).df()


def table_counts(store: Store) -> dict[str, int]:
    out = {}
    for t in _COLUMNS:
        try:
            out[t] = store.con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0]
        except duckdb.CatalogException:  # table not created yet
            out[t] = 0
    return out
