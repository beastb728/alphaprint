"""The live paper account: each evening, replay the day's bars through the approved rules.

Only rules that passed the RULES.md section 0.6 bar are listed in APPROVED; until a rule passes,
the replay records an empty day. India and crypto share one Rs 1 lakh pot (their sessions never
overlap), so each replay starts from the latest recorded equity of either market.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta

import duckdb
import pandas as pd

from alphaprint.core.timeutil import now_ist
from alphaprint.intraday import config, universe
from alphaprint.intraday.backtest import candidates, costs_for
from alphaprint.intraday.engine import Account, run_account
from alphaprint.intraday.rules import BY_NAME, VwapPullback

# Rule names per market that earned paper trading, in priority order (first gets a slot first).
APPROVED: dict[str, tuple[str, ...]] = {"india": (), "crypto": ()}
WARMUP_DAYS = 35  # rolling averages (I1's 20-day volume) need the previous weeks


def current_equity(con: duckdb.DuckDBPyConnection, before: date) -> float:
    row = con.execute("SELECT equity FROM id_paper_equity WHERE day < ? "
                      "ORDER BY day DESC, recorded_at DESC LIMIT 1", [before]).fetchone()
    return float(row[0]) if row else config.START_CASH


def replay(con: duckdb.DuckDBPyConnection, day: date, market: str,
           approved: tuple[str, ...] | None = None,
           log: Callable[[str], None] = print) -> dict:
    names = APPROVED[market] if approved is None else approved
    rules = tuple(BY_NAME[n] for n in names)
    equity = current_equity(con, day)
    trades = pd.DataFrame()
    if rules:
        syms = (universe.universe(con, ("nifty100", "etf")) if market == "india"
                else list(config.CRYPTO_COINS))
        cands = [c for c in candidates(con, market, "1m", syms, rules,
                                       day - timedelta(days=WARMUP_DAYS), day + timedelta(days=1))
                 if c.day == day]
        res = run_account(cands, costs_for(), Account(start_cash=equity),
                          priority={n: i for i, n in enumerate(names)}, tax=True,
                          per_day_cap={VwapPullback.name: VwapPullback.max_per_day})
        trades = res.frame()
    pnl = float(trades["pnl"].sum()) if not trades.empty else 0.0
    now = now_ist()
    con.execute("DELETE FROM id_paper_trades WHERE day=? AND market=?", [day, market])
    if not trades.empty:
        trades["recorded_at"] = now
        con.register("_t", trades)
        con.execute("INSERT INTO id_paper_trades SELECT rule, market, symbol, day, side, entry_ts, "
                    "exit_ts, entry_price, exit_price, qty, fees, pnl, pnl_after_tax, reason, "
                    "recorded_at FROM _t")
        con.unregister("_t")
    con.execute("INSERT OR REPLACE INTO id_paper_equity VALUES (?, ?, ?, ?, ?, ?)",
                [market, day, len(trades), pnl, equity + pnl, now])
    msg = (f"{market} {day}: {len(trades)} trades, P&L Rs {pnl:,.0f}, equity Rs "
           f"{equity + pnl:,.0f}" + ("" if rules else " (no rule has passed yet)"))
    log(msg)
    return {"market": market, "day": str(day), "trades": len(trades), "pnl": pnl}
