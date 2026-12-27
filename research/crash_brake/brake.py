"""Market regime ("crash brake") rules built from NSE index closes.

`brake_series(rule)` returns a boolean Series indexed by trading date d: True means the brake
is ON for the open of the *next* trading day, using only closes up to and including d.

Rule strings (all thresholds in percent):
  ma:<IDX>:<N>            close below its N-day simple average
  dd:<IDX>:<X>            drawdown from the 252-day high worse than -X%
  ret:<IDX>:<N>:<X>       N-day return worse than -X%
  rel:<N>                 SMLCAP 250 / NIFTY 50 ratio below its N-day average (breadth)
  a&b                     both rules on;  a|b  either rule on
IDX: N50, N500, SC250, MC150.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import duckdb
import pandas as pd

STORE = "data/research/full.duckdb"
PRE = Path("data/research/crash_brake/index_pre2020.parquet")
NAMES = {"N50": "NIFTY 50", "N500": "NIFTY 500", "SC250": "NIFTY SMLCAP 250",
         "MC150": "NIFTY MIDCAP 150"}


@lru_cache(maxsize=1)
def closes() -> pd.DataFrame:
    """Wide frame: trading_date x index short name -> close, 2018 onward."""
    con = duckdb.connect(STORE, read_only=True, config={"memory_limit": "300MB", "threads": 2})
    cur = con.execute("SELECT trade_date, symbol, close FROM prices_daily WHERE series='IDX'"
                      ).df()
    con.close()
    cur["trade_date"] = pd.to_datetime(cur["trade_date"])
    parts = [cur]
    if PRE.exists():
        pre = pd.read_parquet(PRE)
        pre["trade_date"] = pd.to_datetime(pre["trade_date"])
        parts.insert(0, pre[pre["trade_date"] < cur["trade_date"].min()])
    df = pd.concat(parts)
    df["trade_date"] = pd.to_datetime(df["trade_date"]).dt.date
    wide = df.pivot_table(index="trade_date", columns="symbol", values="close")
    wide = wide.rename(columns={v: k for k, v in NAMES.items()})
    return wide.sort_index().ffill()


def _one(rule: str) -> pd.Series:
    c = closes()
    p = rule.split(":")
    if p[0] == "ma":
        s = c[p[1]]
        n = int(p[2])
        return s < s.rolling(n, min_periods=n).mean()
    if p[0] == "dd":
        s = c[p[1]]
        return s / s.rolling(252, min_periods=120).max() - 1 < -float(p[2]) / 100
    if p[0] == "ret":
        s = c[p[1]]
        return s / s.shift(int(p[2])) - 1 < -float(p[3]) / 100
    if p[0] == "rel":
        r = c["SC250"] / c["N50"]
        n = int(p[1])
        return r < r.rolling(n, min_periods=n).mean()
    raise ValueError(rule)


def brake_series(rule: str) -> pd.Series:
    if rule in ("none", ""):
        return pd.Series(False, index=closes().index)
    if "|" in rule:
        out = None
        for r in rule.split("|"):
            s = brake_series(r)
            out = s if out is None else out | s
        return out
    if "&" in rule:
        out = None
        for r in rule.split("&"):
            s = brake_series(r)
            out = s if out is None else out & s
        return out
    return _one(rule).fillna(False).astype(bool)


def on_for_open(rule: str, days: list) -> pd.Series:
    """Brake state applying to the open of each trading day in `days` (state at the previous
    index close)."""
    s = brake_series(rule)
    # map each trading day to the last index close strictly before it
    idx = pd.Index(s.index)
    out = {}
    for d in days:
        i = idx.searchsorted(d, side="left") - 1
        out[d] = bool(s.iloc[i]) if i >= 0 else False
    return pd.Series(out)
