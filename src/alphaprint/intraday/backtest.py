"""Backtests of the intraday rules: each rule on its own Rs 1 lakh account (RULES.md 0.6).

`candidates()` runs the path pass for one market and interval; `run_rule()` takes one rule's
candidates through the account and returns the trades and equity; `metrics()` computes the
figures the pass bar uses.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date

import duckdb
import numpy as np
import pandas as pd

from alphaprint.intraday import config, store
from alphaprint.intraday.costs import (
    CRYPTO_STRESS,
    CryptoCosts,
    IndiaIntradayCosts,
    Slippage,
    slippage_for,
)
from alphaprint.intraday.engine import Candidate, Result, iter_days, run_account, simulate
from alphaprint.intraday.rules import STANDARD, VwapPullback

INTERVAL_MIN = {"1m": 1, "5m": 5}


def prev_close_map(con: duckdb.DuckDBPyConnection, symbol: str) -> dict[date, float]:
    """day -> official close of the previous NSE session, for every session day after the
    first in id_daily. Days not in id_daily (today, before the market store has it) fall back to
    the last daily close before them, which is the same thing."""
    rows = con.execute("SELECT trade_date, close FROM id_daily WHERE symbol=? ORDER BY trade_date",
                       [symbol]).fetchall()
    return _PrevClose(rows)


class _PrevClose(dict):
    def __init__(self, rows: list[tuple[date, float]]):
        super().__init__()
        self._days = [r[0] for r in rows]
        self._closes = [r[1] for r in rows]

    def get(self, day, default=None):  # type: ignore[override]
        i = int(np.searchsorted(np.array(self._days, dtype="datetime64[D]"),
                                np.datetime64(day, "D"))) - 1
        return self._closes[i] if i >= 0 else default


def skip_map(con: duckdb.DuckDBPyConnection, symbol: str) -> dict[date, frozenset[str]]:
    out: dict[date, set[str]] = {}
    for d, reason in con.execute("SELECT day, reason FROM id_skip_days WHERE symbol=?",
                                 [symbol]).fetchall():
        out.setdefault(d, set()).add(reason)
    return {d: frozenset(r) for d, r in out.items()}


def candidates(con: duckdb.DuckDBPyConnection, market: str, interval: str, symbols: list[str],
               rules=STANDARD, start: date | None = None, end: date | None = None,
               log: Callable[[str], None] | None = None,
               zero_cost: bool = False) -> list[Candidate]:
    """Path pass for one market. zero_cost=True fills with no slippage (paired with
    costs_for(zero=True), it measures a rule's raw edge before any cost)."""
    session = config.SESSIONS[market]
    out: list[Candidate] = []
    for n, sym in enumerate(symbols, 1):
        bars = store.load_bars(con, market, sym, interval,
                               pd.Timestamp(start, tz="UTC") if start else None,
                               pd.Timestamp(end, tz="UTC") if end else None)
        if bars.empty:
            continue
        pcs = prev_close_map(con, sym) if market == "india" else None
        skips = skip_map(con, sym) if market == "india" else None
        slip = Slippage(0.0, 0.0) if zero_cost else slippage_for(market, sym)
        states: dict[str, dict] = {r.name: {} for r in rules}
        for day in iter_days(bars, sym, session, INTERVAL_MIN[interval], pcs, skips):
            for rule in rules:
                for s in rule.setups(day, states[rule.name]):
                    c = simulate(day, s, slip)
                    if c is not None:
                        out.append(c)
        if log and n % 25 == 0:
            log(f"{market} {interval}: {n}/{len(symbols)} symbols, {len(out):,} candidates")
    return out


ZERO_INDIA = IndiaIntradayCosts(0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
ZERO_CRYPTO = CryptoCosts(0.0, 0.0)


def costs_for(stress: bool = False, zero: bool = False):
    if zero:
        return lambda market: ZERO_INDIA if market == "india" else ZERO_CRYPTO
    india, crypto = IndiaIntradayCosts(), (CRYPTO_STRESS if stress else CryptoCosts())
    return lambda market: india if market == "india" else crypto


def run_rule(cands: list[Candidate], rule: str, symbols: set[str] | None = None,
             start: date | None = None, end: date | None = None, stress: bool = False,
             tax: bool = False, zero: bool = False) -> Result:
    pick = [c for c in cands if c.rule == rule and (symbols is None or c.symbol in symbols)
            and (start is None or c.day >= start) and (end is None or c.day < end)]
    caps = {VwapPullback.name: VwapPullback.max_per_day}
    return run_account(pick, costs_for(stress, zero), tax=tax, per_day_cap=caps)


@dataclass
class Metrics:
    trades: int
    days: int
    pnl: float
    gross: float
    fees: float
    win_rate: float
    avg_trade: float
    avg_net_pct: float  # net P&L per trade, % of position value
    avg_gross_pct: float
    profit_factor: float
    max_drawdown: float  # rupees, peak to trough of the equity curve
    first_half: float
    second_half: float
    after_tax: float

    def as_dict(self) -> dict:
        return self.__dict__.copy()


def metrics(res: Result, all_days: list[date] | None = None) -> Metrics:
    df = res.frame()
    if df.empty:
        return Metrics(0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    value = df["qty"] * df["entry_price"]
    gross = df["pnl"] + df["fees"]
    wins, losses = df.loc[df["pnl"] > 0, "pnl"].sum(), -df.loc[df["pnl"] < 0, "pnl"].sum()
    eq = pd.concat([pd.Series([config.START_CASH]), res.equity.reset_index(drop=True)])
    dd = float((eq.cummax() - eq).max())
    days = sorted(all_days) if all_days else sorted(df["day"].unique())
    mid = days[len(days) // 2]
    return Metrics(
        trades=len(df), days=int(df["day"].nunique()), pnl=float(df["pnl"].sum()),
        gross=float(gross.sum()), fees=float(df["fees"].sum()),
        win_rate=float((df["pnl"] > 0).mean()), avg_trade=float(df["pnl"].mean()),
        avg_net_pct=float((df["pnl"] / value).mean() * 100),
        avg_gross_pct=float((gross / value).mean() * 100),
        profit_factor=float(wins / losses) if losses > 0 else float("inf"),
        max_drawdown=dd,
        first_half=float(df.loc[df["day"] < mid, "pnl"].sum()),
        second_half=float(df.loc[df["day"] >= mid, "pnl"].sum()),
        after_tax=float(df["pnl_after_tax"].sum()))


def passes(m: Metrics, market: str, holdout: Metrics | None = None) -> tuple[bool, list[str]]:
    """The section 0.6 bar. Returns (passed, reasons it failed)."""
    why = []
    need = 100 if market == "india" else 300
    if m.trades < need:
        why.append(f"only {m.trades} trades (needs {need})")
    if m.pnl <= 0:
        why.append("lost money after fees")
    if m.first_half <= 0 or m.second_half <= 0:
        why.append("not profitable in both halves")
    if m.profit_factor < 1.2:
        why.append(f"profit factor {m.profit_factor:.2f} < 1.2")
    if m.max_drawdown >= 10_000:
        why.append(f"worst drop Rs {m.max_drawdown:,.0f} (limit Rs 10,000)")
    if holdout is not None and holdout.pnl <= 0:
        why.append("lost money in the held-back period")
    return (not why), why
