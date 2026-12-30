"""The India universe and the daily context copied from other stores.

- Nifty 100 members: NSE's published list (one CSV, one request).
- NIFTYBEES: the index ETF used by the momentum rule.
- Liquid others: NSE EQ-series stocks with a median daily traded value of at least Rs 20 crore
  over the last 60 sessions (from the market store's bhavcopy prices). Needed by the Phase 2
  filing-shock rule; archived nightly from now on.

The market and filings stores belong to other workstreams: they are only opened read-only, and
their rows are copied into this store's id_daily and id_skip_days tables.
"""

from __future__ import annotations

import io
from collections.abc import Callable
from datetime import date

import duckdb
import pandas as pd

from alphaprint.core.http import Fetcher, FetchError
from alphaprint.intraday import config

NIFTY100_URL = "https://nsearchives.nseindia.in/content/indices/ind_nifty100list.csv"
_ETF_HINTS = ("BEES", "ETF", "IETF", "GOLD", "SILVER", "LIQUID", "NIFTY", "SENSEX", "MON100")


def fetch_nifty100(fetcher: Fetcher | None = None) -> list[str]:
    f = fetcher or Fetcher(default_interval=2.0)
    df = pd.read_csv(io.BytesIO(f.get(NIFTY100_URL).content))
    return sorted(df["Symbol"].astype(str).str.strip())


def liquid_symbols(market_db=None, sessions: int = 60,
                   min_turnover: float = config.LIQUID_TURNOVER) -> list[str]:
    con = duckdb.connect(str(market_db or config.MARKET_DB), read_only=True)
    try:
        rows = con.execute("""
            WITH d AS (SELECT DISTINCT trade_date FROM prices_daily
                       WHERE exchange='NSE' AND series='EQ'
                       ORDER BY trade_date DESC LIMIT ?)
            SELECT symbol FROM prices_daily
            WHERE exchange='NSE' AND series='EQ' AND trade_date IN (SELECT trade_date FROM d)
            GROUP BY symbol HAVING median(turnover) >= ? AND count(*) >= ? * 0.8
            ORDER BY median(turnover) DESC""", [sessions, min_turnover, sessions]).fetchall()
    finally:
        con.close()
    return [r[0] for r in rows if not any(h in r[0] for h in _ETF_HINTS)]


def refresh_universe(con: duckdb.DuckDBPyConnection, log: Callable[[str], None] = print,
                     fetcher: Fetcher | None = None) -> list[str]:
    """Rebuild the India universe. Symbols never drop out of the archive once added: a stock
    that later falls below the liquidity bar keeps its history."""
    today = date.today()
    groups: dict[str, str] = {}
    try:
        for s in liquid_symbols():
            groups[s] = "liquid"
    except duckdb.Error as exc:
        log(f"market store busy, liquid list not refreshed: {exc}")
    try:
        for s in fetch_nifty100(fetcher):
            groups[s] = "nifty100"
    except (FetchError, ValueError, KeyError) as exc:  # keep the previous list
        log(f"Nifty 100 list not refreshed: {exc}")
    groups[config.INDEX_ETF] = "etf"
    for sym, grp in groups.items():
        con.execute("INSERT INTO id_universe VALUES ('india', ?, ?, ?) ON CONFLICT (market, "
                    "symbol) DO UPDATE SET grp = excluded.grp", [sym, grp, today])
    rows = con.execute("SELECT symbol FROM id_universe WHERE market='india' ORDER BY symbol")
    return [r[0] for r in rows.fetchall()]


def universe(con: duckdb.DuckDBPyConnection, groups: tuple[str, ...] | None = None) -> list[str]:
    q = "SELECT symbol FROM id_universe WHERE market='india'"
    if groups:
        q += " AND grp IN (" + ",".join("?" * len(groups)) + ")"
    return [r[0] for r in con.execute(q + " ORDER BY symbol", list(groups or ())).fetchall()]


def refresh_daily(con: duckdb.DuckDBPyConnection, symbols: list[str], since: date,
                  log: Callable[[str], None] = print) -> int:
    """Copy NSE daily closes and turnover for `symbols` from the market store."""
    try:
        src = duckdb.connect(str(config.MARKET_DB), read_only=True)
    except duckdb.Error as exc:
        log(f"market store busy, daily closes not refreshed: {exc}")
        return 0
    try:
        src.register("_syms", pd.DataFrame({"symbol": symbols}))
        df = src.execute(
            "SELECT symbol, trade_date, close, turnover FROM prices_daily WHERE exchange='NSE' "
            "AND series='EQ' AND trade_date >= ? AND symbol IN (SELECT symbol FROM _syms)",
            [since]).df()
    finally:
        src.close()
    con.register("_d", df)
    con.execute("INSERT OR REPLACE INTO id_daily SELECT symbol, trade_date, close, turnover "
                "FROM _d")
    con.unregister("_d")
    return len(df)


def next_session_day(local: pd.Timestamp, mod: int) -> date | None:
    """The weekday session a filing made outside market hours lands before; None for a filing
    made during a weekday session (that one is Phase 2's filing-shock rule)."""
    if local.weekday() < 5 and config.INDIA.open_min <= mod < config.INDIA.close_min:
        return None
    day = local.normalize()
    if local.weekday() < 5 and mod >= config.INDIA.close_min:
        day += pd.Timedelta(days=1)
    while day.weekday() >= 5:
        day += pd.Timedelta(days=1)
    return day.date()


def refresh_skip_days(con: duckdb.DuckDBPyConnection, symbols: list[str], since: date,
                      log: Callable[[str], None] = print) -> int:
    """Days the gap-fade rule skips (RULES.md R4):
    - 'overnight_filing': a BSE filing between the previous session's 15:30 and 9:15 IST;
      it is stored against the next calendar weekday and the replay checks the session date;
    - 'results': a results filing dated that day (results dates are announced days ahead);
    - 'corp_action': an ex-date that day (dividend, split, bonus, rights)."""
    rows: list[tuple[str, date, str]] = []
    try:
        f = duckdb.connect(str(config.FILINGS_DB), read_only=True)
        try:
            f.register("_syms", pd.DataFrame({"symbol": symbols}))
            for sym, ts, cat in f.execute(
                    "SELECT symbol, first_public_at, "
                    "json_extract_string(payload, '$.category') FROM events "
                    "WHERE source='bse_ann' AND event_type='announcement' "
                    "AND first_public_at >= ? AND symbol IN (SELECT symbol FROM _syms)",
                    [pd.Timestamp(since, tz=config.INDIA.tz)]).fetchall():
                local = pd.Timestamp(ts).tz_convert(config.INDIA.tz)
                mod = local.hour * 60 + local.minute
                if cat == "Result":
                    rows.append((sym, local.date(), "results"))
                session = next_session_day(local, mod)
                if session is not None:
                    rows.append((sym, session, "overnight_filing"))
        finally:
            f.close()
    except duckdb.Error as exc:
        log(f"filings store busy, filing skip days not refreshed: {exc}")
    try:
        m = duckdb.connect(str(config.MARKET_DB), read_only=True)
        try:
            m.register("_syms", pd.DataFrame({"symbol": symbols}))
            rows += [(s, d, "corp_action") for s, d in m.execute(
                "SELECT symbol, ex_date FROM corporate_actions WHERE ex_date >= ? "
                "AND symbol IN (SELECT symbol FROM _syms)", [since]).fetchall()]
        finally:
            m.close()
    except duckdb.Error as exc:
        log(f"market store busy, corporate actions not refreshed: {exc}")
    if rows:
        df = pd.DataFrame(rows, columns=["symbol", "day", "reason"]).drop_duplicates()
        con.register("_skip", df)
        con.execute("INSERT OR IGNORE INTO id_skip_days SELECT symbol, day, reason FROM _skip")
        con.unregister("_skip")
    return len(rows)
