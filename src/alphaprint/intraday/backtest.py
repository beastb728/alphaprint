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


def add_crypto_extras(con: duckdb.DuckDBPyConnection, coin: str,
                      bars: pd.DataFrame) -> pd.DataFrame:
    """Per-bar inputs of I5, computed on the full 24-hour bar stream before the window cut:
    vol24  mean volume per minute over the 1,440 minutes before the bar (the bar excluded);
    oi_chg5  change in open interest between the latest 5-minute snapshots at the bar's close
             and five minutes earlier (NaN where there is no open-interest data)."""
    out = bars.copy()
    out["vol24"] = out["volume"].rolling(1440, min_periods=1440).mean().shift(1)
    try:
        oi = con.execute("SELECT ts, oi FROM id_oi WHERE symbol=? ORDER BY ts", [coin]).df()
    except duckdb.Error:
        oi = pd.DataFrame(columns=["ts", "oi"])
    out["oi_chg5"] = np.nan
    if not oi.empty:
        oi["ts"] = pd.to_datetime(oi["ts"], utc=True)
        oi = oi.sort_values("ts")
        close_t = out["ts"] + pd.Timedelta(minutes=1)
        now = pd.merge_asof(pd.DataFrame({"t": close_t}), oi, left_on="t", right_on="ts",
                            direction="backward", tolerance=pd.Timedelta(minutes=10))["oi"]
        before = pd.merge_asof(pd.DataFrame({"t": close_t - pd.Timedelta(minutes=5)}), oi,
                               left_on="t", right_on="ts", direction="backward",
                               tolerance=pd.Timedelta(minutes=10))["oi"]
        out["oi_chg5"] = (now / before - 1).to_numpy()
    return out


def funding_info(con: duckdb.DuckDBPyConnection, coin: str, days: int = 90) -> dict[date, dict]:
    """Per UTC day: the last settled rate before 15:30 UTC and the 16:00 settlement's rate, each
    with its percentile rank among the settlements of the previous `days` days (past only)."""
    try:
        f = con.execute("SELECT funding_time, rate FROM id_funding WHERE symbol=? "
                        "ORDER BY funding_time", [coin]).df()
    except duckdb.Error:
        return {}
    if f.empty:
        return {}
    f["t"] = pd.to_datetime(f["funding_time"], utc=True).dt.round("min")
    t = f["t"].dt.tz_convert("UTC").dt.tz_localize(None).to_numpy()  # naive UTC
    r = f["rate"].to_numpy(float)
    window = np.timedelta64(days, "D")

    def pct_at(i: int) -> float:
        lo = np.searchsorted(t, t[i] - window)
        past = r[lo:i]
        if len(past) < days * 2:  # need most of the 90 days (3 settlements a day at 8h)
            return float("nan")
        return float((past < r[i]).mean())

    out: dict[date, dict] = {}
    for d in sorted(set(f["t"].dt.date)):
        cut = np.datetime64(pd.Timestamp(d) + pd.Timedelta(hours=15, minutes=30))
        i_sig = int(np.searchsorted(t, cut, side="right")) - 1
        at16 = np.datetime64(pd.Timestamp(d) + pd.Timedelta(hours=16))
        i16 = int(np.searchsorted(t, at16))
        info: dict = {}
        if i_sig >= 0 and t[i_sig] > cut - np.timedelta64(1, "D"):
            info["fund_sig_rate"], info["fund_sig_pct"] = float(r[i_sig]), pct_at(i_sig)
        if i16 < len(t) and t[i16] == at16:
            info["fund_1600_rate"], info["fund_1600_pct"] = float(r[i16]), pct_at(i16)
        out[d] = info
    return out


def candidates(con: duckdb.DuckDBPyConnection, market: str, interval: str, symbols: list[str],
               rules=STANDARD, start: date | None = None, end: date | None = None,
               log: Callable[[str], None] | None = None,
               zero_cost: bool = False, crypto_extras: bool = False,
               session=None) -> list[Candidate]:
    """Path pass for one market. zero_cost=True fills with no slippage (paired with
    costs_for(zero=True), it measures a rule's raw edge before any cost)."""
    session = session or config.SESSIONS[market]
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
        cols: tuple[str, ...] = ()
        finfo = None
        if crypto_extras and market == "crypto":
            bars = add_crypto_extras(con, sym, bars)
            cols = ("vol24", "oi_chg5")
            finfo = funding_info(con, sym)
        for day in iter_days(bars, sym, session, INTERVAL_MIN[interval], pcs, skips,
                             extra_cols=cols, info=finfo):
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
    caps = {VwapPullback.name: VwapPullback.max_per_day, "I5": 99}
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
