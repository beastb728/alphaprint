"""Paper ledger: the backtest engine run one step at a time, persisted in `bt_paper_*` tables.

`paper_step(store, day)`:

1. Loads the account's state (the engine's `Book`) saved by the previous step.
2. Reads signals that became public since the previous step, up to the end of `day` (the
   first step reads `day` itself, plus vetoes and throttles from the previous 120 days that
   may still be active). Each becomes an order due at `Store.next_open(as_of)`.
3. Runs every trading day after the previous step, up to `day`, for which the store has
   prices: due orders fill at that day's open, positions are marked at the close. Orders due
   at an open the store has no prices for yet stay pending until a later step.
4. Saves orders, fills, a position snapshot, daily cash and equity, flags and the new state,
   all in one transaction.

Steps run in date order. Re-running a step that is already recorded changes nothing and
returns the recorded result; `force=True` recomputes the latest step from the state before it
(deterministic, so the rows come out the same).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import Any

import pandas as pd

from alphaprint.backtest.data import Calendar, PricePanel, normalise_signals
from alphaprint.backtest.engine import BacktestConfig, Book, Order, Simulator, Window
from alphaprint.core.store import Store
from alphaprint.core.timeutil import at_ist, now_ist

FIRST_STEP_WINDOW_LOOKBACK = timedelta(days=120)

_TABLES = """
CREATE TABLE IF NOT EXISTS bt_paper_steps (
    account VARCHAR NOT NULL, step_date DATE NOT NULL, signals_run VARCHAR,
    window_start TIMESTAMPTZ, window_end TIMESTAMPTZ, processed_through DATE,
    prices_through DATE, cash DOUBLE, equity DOUBLE, positions INTEGER, new_orders INTEGER,
    fills INTEGER, state JSON, created_at TIMESTAMPTZ,
    PRIMARY KEY (account, step_date)
);
CREATE TABLE IF NOT EXISTS bt_paper_orders (
    account VARCHAR NOT NULL, step_date DATE NOT NULL, order_id INTEGER NOT NULL,
    kind VARCHAR, security_key VARCHAR, isin VARCHAR, symbol VARCHAR, fill_date DATE,
    signal_code VARCHAR, strength DOUBLE, hold_days INTEGER, as_of VARCHAR, reason VARCHAR
);
CREATE TABLE IF NOT EXISTS bt_paper_fills (
    account VARCHAR NOT NULL, step_date DATE NOT NULL, trade_date DATE NOT NULL,
    security_key VARCHAR, symbol VARCHAR, side VARCHAR, quantity DOUBLE, ref_price DOUBLE,
    price DOUBLE, value DOUBLE, costs DOUBLE, slippage DOUBLE, reason VARCHAR,
    signal_code VARCHAR
);
CREATE TABLE IF NOT EXISTS bt_paper_positions (
    account VARCHAR NOT NULL, step_date DATE NOT NULL, security_key VARCHAR, isin VARCHAR,
    symbol VARCHAR, quantity DOUBLE, cost_basis DOUBLE, entry_date DATE, entry_price DOUBLE,
    exit_due DATE, signal_code VARCHAR, last_price DOUBLE, last_mark DATE,
    market_value DOUBLE, stale BOOLEAN
);
CREATE TABLE IF NOT EXISTS bt_paper_cash (
    account VARCHAR NOT NULL, step_date DATE NOT NULL, trade_date DATE NOT NULL,
    cash DOUBLE, gross DOUBLE, equity DOUBLE, positions INTEGER, stale INTEGER,
    throttle DOUBLE, cum_costs DOUBLE, cum_slippage DOUBLE, cum_tax DOUBLE,
    cum_dividends DOUBLE
);
CREATE TABLE IF NOT EXISTS bt_paper_flags (
    account VARCHAR NOT NULL, step_date DATE NOT NULL, trade_date DATE, security_key VARCHAR,
    symbol VARCHAR, kind VARCHAR, code VARCHAR, detail VARCHAR
);
"""
_DATA_TABLES = ("bt_paper_orders", "bt_paper_fills", "bt_paper_positions", "bt_paper_cash",
                "bt_paper_flags")


@dataclass
class PaperStepResult:
    account: str
    step_date: date
    already_applied: bool
    processed_days: list[date]
    prices_through: date | None
    cash: float
    equity: float
    new_orders: int
    fills: pd.DataFrame
    positions: pd.DataFrame
    pending: int
    warnings: list[str] = field(default_factory=list)


def ensure_tables(store: Store) -> None:
    store.con.execute(_TABLES)


def paper_step(store: Store, day: date, account: str = "default",
               signals_run: str | None = None, codes: list[str] | None = None,
               config: BacktestConfig | None = None, force: bool = False) -> PaperStepResult:
    cfg = config or BacktestConfig(liquidate_at_end=False)
    ensure_tables(store)
    con = store.con
    latest = con.execute("SELECT max(step_date) FROM bt_paper_steps WHERE account = ?",
                         [account]).fetchall()[0][0]
    exists = con.execute("SELECT count(*) FROM bt_paper_steps WHERE account = ? AND "
                         "step_date = ?", [account, day]).fetchall()[0][0] > 0
    if exists and not force:
        return _recorded(store, account, day)
    if latest is not None and day < latest:
        raise ValueError(f"paper steps run in date order: {account!r} is already at {latest}; "
                         f"{day} would rewrite history")

    con.execute("BEGIN TRANSACTION")
    try:
        if exists:  # force: drop the latest step and recompute it from the state before it
            for t in _DATA_TABLES + ("bt_paper_steps",):
                con.execute(f"DELETE FROM {t} WHERE account = ? AND step_date = ?",
                            [account, day])
        prev_rows = con.execute(
            "SELECT step_date, state, window_end FROM bt_paper_steps WHERE account = ? "
            "ORDER BY step_date DESC LIMIT 1", [account]).fetchall()
        prev = prev_rows[0] if prev_rows else None
        result = _run_step(store, day, account, signals_run, codes, cfg, prev)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise
    return result


def _run_step(store: Store, day: date, account: str, signals_run: str | None,
              codes: list[str] | None, cfg: BacktestConfig, prev: tuple | None
              ) -> PaperStepResult:
    con = store.con
    warnings: list[str] = []
    if prev is None:
        book = Book(cash=cfg.initial_capital, initial_capital=cfg.initial_capital)
        window_start = at_ist(day, time(0, 0))
    else:
        book = Book.from_dict(json.loads(prev[1]) if isinstance(prev[1], str) else prev[1])
        window_start = pd.Timestamp(prev[2]).to_pydatetime()
    window_end = at_ist(day + timedelta(days=1), time(0, 0))

    sigs = normalise_signals(store.signals(run_id=signals_run, codes=codes))
    if not sigs.empty:
        in_window = (sigs["as_of"] >= window_start) & (sigs["as_of"] < window_end)
        if prev is None:  # still-active vetoes and throttles from before the first step
            early = (sigs["kind"].isin(["veto", "throttle"])
                     & (sigs["as_of"] >= window_start - FIRST_STEP_WINDOW_LOOKBACK)
                     & (sigs["as_of"] < window_start))
            in_window |= early
        sigs = sigs[in_window].reset_index(drop=True)

    prices_through = con.execute("SELECT max(trade_date) FROM prices_daily WHERE exchange = ?",
                                 [cfg.exchange]).fetchall()[0][0]
    starts = [day] + ([book.last_day] if book.last_day else [])
    starts += [p.entry_date for p in book.positions.values()]
    starts += [o.fill_date for o in book.pending]
    if not sigs.empty:
        starts.append(sigs["as_of"].min().date())
    first = min(starts)
    cal = Calendar.from_store(store, first - timedelta(days=10), day + timedelta(days=200),
                              cfg.exchange)

    keys_isin = {p.isin for p in book.positions.values() if p.isin}
    keys_isin |= {o.isin for o in book.pending if o.isin}
    keys_sym = {p.symbol for p in book.positions.values() if not p.isin and p.symbol}
    keys_sym |= {o.symbol for o in book.pending if not o.isin and o.symbol}
    if not sigs.empty:
        keys_isin |= set(sigs["isin"].dropna())
        keys_sym |= set(sigs.loc[sigs["isin"].isna(), "symbol"].dropna())
    lookback = timedelta(days=int(cfg.adv_window * 1.6) + 30)
    panel = PricePanel.load(store, first - lookback, day, isins=sorted(keys_isin),
                            symbols=sorted(keys_sym), exchange=cfg.exchange,
                            series=cfg.series, adv_window=cfg.adv_window,
                            adv_min_bars=cfg.adv_min_bars)

    n_before = {name: len(getattr(book, name)) for name in
                ("fills", "equity", "flags", "skipped")}
    sim = Simulator(cfg, cal, panel, book)
    sim.ingest(sigs)
    created = _created_frame(sim.created)

    lo = book.last_day + timedelta(days=1) if book.last_day else day
    days = [d for d in cal.between(lo, day)
            if prices_through is not None and d <= prices_through]
    if prices_through is None or prices_through < day:
        warnings.append(f"prices loaded through {prices_through}; opens after that wait for "
                        "the next step")
    for d in days:
        sim.process_day(d)

    _write_step(store, account, day, signals_run, window_start, window_end, days,
                prices_through, book, n_before, created)
    return _recorded(store, account, day, warnings=warnings, processed=days)


def _created_frame(created: list[Order | Window]) -> pd.DataFrame:
    """Orders (entries, exits) and windows (vetoes, throttles) made from this step's signals."""
    rows = []
    for i, item in enumerate(created):
        if isinstance(item, Order):
            rows.append({"order_id": item.order_id, "kind": item.kind, "security_key": item.key,
                         "isin": item.isin, "symbol": item.symbol, "fill_date": item.fill_date,
                         "signal_code": item.signal_code, "strength": item.strength,
                         "hold_days": item.hold_days, "as_of": item.as_of,
                         "reason": item.reason})
        else:
            rows.append({"order_id": -(i + 1), "kind": item.kind, "security_key": item.key,
                         "isin": None, "symbol": None, "fill_date": item.start,
                         "signal_code": item.signal_code, "strength": item.strength,
                         "hold_days": None, "as_of": None,
                         "reason": f"{item.reason} (until {item.end})"})
    return pd.DataFrame(rows)


def _write_step(store: Store, account: str, day: date, signals_run: str | None,
                window_start: datetime, window_end: datetime, days: list[date],
                prices_through: date | None, book: Book, n_before: dict[str, int],
                orders: pd.DataFrame) -> None:
    con = store.con

    def insert(table: str, rows: list[dict[str, Any]] | pd.DataFrame) -> None:
        df = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
        if df.empty:
            return
        df = df.copy()
        df.insert(0, "step_date", day)
        df.insert(0, "account", account)
        con.execute("SELECT 1").fetchall()  # close any half-read result before register
        con.register("_bt_rows", df)
        try:
            con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM _bt_rows")
        finally:
            con.unregister("_bt_rows")

    insert("bt_paper_orders", orders)

    fills = pd.DataFrame(book.fills[n_before["fills"]:])
    if not fills.empty:
        fills = fills.rename(columns={"date": "trade_date", "key": "security_key"})
        fills = fills.drop(columns=["as_of"])
    insert("bt_paper_fills", fills)

    insert("bt_paper_positions", [{
        "security_key": p.key, "isin": p.isin, "symbol": p.symbol, "quantity": p.quantity,
        "cost_basis": p.cost_basis, "entry_date": p.entry_date, "entry_price": p.entry_price,
        "exit_due": p.exit_due, "signal_code": p.signal_code, "last_price": p.last_price,
        "last_mark": p.last_mark, "market_value": p.quantity * p.last_price,
        "stale": p.stale_since is not None} for p in book.positions.values()])

    cash_rows = pd.DataFrame(book.equity[n_before["equity"]:])
    if not cash_rows.empty:
        cash_rows = cash_rows.rename(columns={"date": "trade_date"})
    insert("bt_paper_cash", cash_rows)

    flags = [{"trade_date": f["date"], "security_key": f["key"], "symbol": f["symbol"],
              "kind": "flag", "code": f["flag"], "detail": f["detail"]}
             for f in book.flags[n_before["flags"]:]]
    flags += [{"trade_date": s["date"], "security_key": s["key"], "symbol": s["symbol"],
               "kind": "entry_skipped", "code": s["reason"], "detail": s["signal_code"]}
              for s in book.skipped[n_before["skipped"]:]]
    insert("bt_paper_flags", flags)

    gross = sum(p.quantity * p.last_price for p in book.positions.values())
    con.execute(
        "INSERT INTO bt_paper_steps VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [account, day, signals_run, window_start, window_end, days[-1] if days else None,
         prices_through, book.cash, book.cash + gross, len(book.positions),
         len(orders), len(fills), json.dumps(book.to_dict()), now_ist()])


def _recorded(store: Store, account: str, day: date, warnings: list[str] | None = None,
              processed: list[date] | None = None) -> PaperStepResult:
    con = store.con
    row = con.execute(
        "SELECT prices_through, cash, equity, new_orders, state FROM bt_paper_steps "
        "WHERE account = ? AND step_date = ?", [account, day]).fetchall()[0]
    fills = con.execute("SELECT * EXCLUDE (account) FROM bt_paper_fills WHERE account = ? AND "
                        "step_date = ? ORDER BY trade_date, side DESC, security_key",
                        [account, day]).df()
    positions = con.execute("SELECT * EXCLUDE (account) FROM bt_paper_positions WHERE "
                            "account = ? AND step_date = ? ORDER BY security_key",
                            [account, day]).df()
    state = json.loads(row[4]) if isinstance(row[4], str) else row[4]
    return PaperStepResult(
        account=account, step_date=day, already_applied=processed is None,
        processed_days=processed or [], prices_through=row[0], cash=float(row[1]),
        equity=float(row[2]), new_orders=int(row[3]), fills=fills, positions=positions,
        pending=len(state.get("pending", [])), warnings=warnings or [])


def ledger_tables(store: Store, account: str = "default") -> dict[str, pd.DataFrame]:
    """All paper rows for an account, for inspection and tests."""
    ensure_tables(store)
    out = {}
    for t in ("bt_paper_steps",) + _DATA_TABLES:
        cols = "* EXCLUDE (created_at, state)" if t == "bt_paper_steps" else "*"
        out[t] = store.con.execute(f"SELECT {cols} FROM {t} WHERE account = ? ORDER BY ALL",
                                   [account]).df()
    return out
