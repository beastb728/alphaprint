"""Benchmarks built from the store's own prices.

- Equal-weight universe: each day, the mean return of every security with a bar that day and
  on its previous bar (delisted stocks are in it until their last bar). Split and bonus
  ex-dates are adjusted with `corporate_actions.adj_factor`, as `Store.prices(adjusted=True)`
  does. Daily moves larger than `max_abs_return` are dropped as probable data errors.
- Nifty proxy: if the store holds an index series (symbol "NIFTY 50" by default) it is used.
  Otherwise the 50 most traded securities by trailing median daily value, re-ranked at each
  month start and equal-weighted. Market caps are not in the store, so liquidity stands in
  for size; the proxy tracks large caps, not the index's exact weights.

Each benchmark comes as close-to-close (`*_ret`) and open-to-open (`*_ret_oo`) daily returns;
the event study uses open-to-open to match fills at the open.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date

import numpy as np
import pandas as pd

from alphaprint.core.store import Store

_RETURNS_SQL = """
WITH base AS (
    SELECT isin, trade_date, open, close, volume, turnover,
           row_number() OVER (PARTITION BY isin, trade_date
                              ORDER BY volume DESC NULLS LAST, series) AS rn
    FROM prices_daily
    WHERE exchange = ? AND trade_date BETWEEN ? AND ? AND isin IS NOT NULL
      AND close IS NOT NULL AND close > 0 {series_clause}
),
b AS (SELECT * EXCLUDE (rn) FROM base WHERE rn = 1),
l AS (
    SELECT *, lag(trade_date) OVER w AS prev_date, lag(close) OVER w AS prev_close_raw,
           lag(open) OVER w AS prev_open_raw
    FROM b WINDOW w AS (PARTITION BY isin ORDER BY trade_date)
),
f AS (
    SELECT l.isin, l.trade_date, coalesce(product(ca.adj_factor), 1.0) AS step
    FROM l LEFT JOIN corporate_actions ca
      ON ca.isin = l.isin AND ca.ex_date > l.prev_date AND ca.ex_date <= l.trade_date
     AND ca.adj_factor IS NOT NULL
    GROUP BY l.isin, l.trade_date
)
SELECT l.trade_date, l.isin,
       l.close / (l.prev_close_raw * f.step) - 1 AS ret_cc,
       CASE WHEN l.open > 0 AND l.prev_open_raw > 0
            THEN l.open / (l.prev_open_raw * f.step) - 1 END AS ret_oo,
       l.close * l.volume AS value
FROM l JOIN f USING (isin, trade_date)
ORDER BY l.trade_date, l.isin
"""


def universe_returns(store: Store, start: date, end: date, exchange: str = "NSE",
                     series: Sequence[str] | None = ("EQ", "BE"),
                     max_abs_return: float = 0.5) -> pd.DataFrame:
    """Long frame (trade_date, isin, ret_cc, ret_oo, value). The first bar of each security in
    the window has no return."""
    clause, params = "", [exchange, start, end]
    if series:
        clause = "AND list_contains(?::VARCHAR[], series)"
        params.append(list(series))
    df = store.con.execute(_RETURNS_SQL.format(series_clause=clause), params).df()
    if df.empty:
        return df
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    for col in ("ret_cc", "ret_oo"):
        bad = df[col].abs() > max_abs_return
        df.loc[bad, col] = np.nan
    df.attrs["dropped_moves"] = int((df["ret_cc"].isna() & df["value"].notna()).sum())
    return df


def build_benchmarks(store: Store, start: date, end: date, exchange: str = "NSE",
                     series: Sequence[str] | None = ("EQ", "BE"), top_n: int = 50,
                     rank_window: int = 60, index_symbol: str = "NIFTY 50",
                     max_abs_return: float = 0.5) -> pd.DataFrame:
    """Daily benchmark returns and indices (start = 1.0), indexed by trade date."""
    rets = universe_returns(store, start, end, exchange, series, max_abs_return)
    if rets.empty:
        return pd.DataFrame()
    cc = rets.pivot(index="trade_date", columns="isin", values="ret_cc").sort_index()
    oo = rets.pivot(index="trade_date", columns="isin", values="ret_oo").sort_index()
    value = rets.pivot(index="trade_date", columns="isin", values="value").sort_index()

    out = pd.DataFrame(index=cc.index)
    out["ew_ret"] = cc.mean(axis=1, skipna=True)
    out["ew_ret_oo"] = oo.mean(axis=1, skipna=True)
    out["ew_n"] = cc.notna().sum(axis=1)

    index_rows = _index_series(store, start, end, index_symbol)
    if index_rows is not None and len(index_rows) > 1:
        idx = index_rows.reindex(out.index)
        out["nifty_ret"] = idx["close"].pct_change(fill_method=None)
        out["nifty_ret_oo"] = idx["open"].pct_change(fill_method=None)
        out["nifty_n"] = 1
        out.attrs["nifty_source"] = f"index series {index_symbol!r}"
    else:
        med = value.rolling(rank_window, min_periods=min(20, rank_window)).median().shift(1)
        months = pd.Series(pd.to_datetime(out.index).to_period("M"), index=out.index)
        first_days = months.ne(months.shift()).to_numpy()
        members = pd.DataFrame(False, index=out.index, columns=cc.columns)
        current = pd.Series(False, index=cc.columns)
        for i, d in enumerate(out.index):
            if first_days[i]:
                ranks = med.loc[d].dropna()
                if not ranks.empty:
                    top = ranks.nlargest(top_n).index
                    current = pd.Series(cc.columns.isin(top), index=cc.columns)
            members.loc[d] = current.to_numpy()
        out["nifty_ret"] = cc.where(members).mean(axis=1, skipna=True)
        out["nifty_ret_oo"] = oo.where(members).mean(axis=1, skipna=True)
        out["nifty_n"] = cc.where(members).notna().sum(axis=1)
        out.attrs["nifty_source"] = (f"top {top_n} by {rank_window}-day median traded value, "
                                     "equal weight, monthly")
    for col in ("ew", "nifty"):
        out[f"{col}_ret"] = out[f"{col}_ret"].fillna(0.0)
        out[f"{col}_ret_oo"] = out[f"{col}_ret_oo"].fillna(0.0)
        out[f"{col}_index"] = (1 + out[f"{col}_ret"]).cumprod()
        out[f"{col}_index_oo"] = (1 + out[f"{col}_ret_oo"]).cumprod()
    out.attrs["dropped_moves"] = rets.attrs.get("dropped_moves", 0)
    return out


def _index_series(store: Store, start: date, end: date, symbol: str) -> pd.DataFrame | None:
    rows = store.con.execute(
        "SELECT trade_date, open, close FROM prices_daily WHERE upper(symbol) = upper(?) "
        "AND trade_date BETWEEN ? AND ? ORDER BY trade_date", [symbol, start, end]).df()
    if rows.empty:
        return None
    rows["trade_date"] = pd.to_datetime(rows["trade_date"]).dt.date
    return rows.drop_duplicates("trade_date").set_index("trade_date")
