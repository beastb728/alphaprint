"""Daily market-wide features for S8, one row per UTC day, stamped with when they are knowable.

Row `day` describes the market at that day's close; `available_at` is the next 00:00 UTC
(05:30 IST), the close of the last daily candle used. Every input is at or before it:
- basis: daily closes of the quarterly future and of spot (both close 23:59:59.999 UTC);
- funding: settlements stamped inside the day (00:00, 08:00, 16:00 UTC for Binance);
- skew: estimates stamped inside the day or exactly at its end;
- DVOL: the candle that opens at the day's 00:00 and closes at available_at;
- open interest: the last 5-minute snapshot of the day.

Annualised basis = (F / S - 1) * 365 / days_to_expiry, on the nearest quarterly contract with at
least `min_days` to expiry (USD-M preferred, COIN-M before USD-M quarterlies existed).
Annualised funding = mean(rate * 24 / interval_hours) * 365 over the day's settlements.
"""

from __future__ import annotations

from datetime import UTC, datetime

import numpy as np
import pandas as pd

from alphaprint.core.store import Store
from alphaprint.crypto import tables
from alphaprint.crypto.binance import contract_expiry

ASSETS = ("BTC", "ETH")
MIN_DAYS_TO_EXPIRY = 30
DERIBIT_OFFSET_WINDOW = 180  # days of overlap used to align Deribit funding with Binance


def _day(ts: pd.Series) -> pd.Series:
    """UTC calendar day of a timestamp (a stamp exactly at 00:00 belongs to the day before:
    it is the end of that day)."""
    t = pd.to_datetime(ts, utc=True) - pd.Timedelta(microseconds=1)
    return t.dt.tz_convert("UTC").dt.date


def basis_series(klines: pd.DataFrame, asset: str,
                 min_days: float = MIN_DAYS_TO_EXPIRY) -> pd.Series:
    """Annualised quarterly basis per UTC day for one asset."""
    spot = klines[(klines["market"] == "spot") & (klines["symbol"] == f"{asset}USDT")]
    if spot.empty:
        return pd.Series(dtype=float)
    spot = spot.assign(day=_day(spot["close_time"])).set_index("day")["close"]
    fut = klines[klines["market"].isin(["um", "cm"]) & klines["symbol"].str.startswith(
        (f"{asset}USDT_", f"{asset}USD_"))].copy()
    if fut.empty:
        return pd.Series(dtype=float)
    fut["expiry"] = fut["symbol"].map(contract_expiry)
    fut["day"] = _day(fut["close_time"])
    fut["dte"] = (pd.to_datetime(fut["expiry"], utc=True)
                  - pd.to_datetime(fut["close_time"], utc=True)).dt.total_seconds() / 86400
    fut = fut[fut["dte"] >= min_days]
    fut["pref"] = (fut["market"] != "um").astype(int)  # USD-M first
    fut = fut.sort_values(["day", "pref", "dte"]).drop_duplicates("day", keep="first")
    fut = fut.set_index("day")
    s = spot.reindex(fut.index)
    out = (fut["close"] / s - 1.0) * 365.0 / fut["dte"]
    return out.dropna().sort_index()


def funding_series(funding: pd.DataFrame, asset: str) -> pd.Series:
    """Annualised funding per UTC day: Binance where it exists, else Deribit shifted by the
    median Binance-minus-Deribit gap of the last DERIBIT_OFFSET_WINDOW overlapping days."""
    def daily(df: pd.DataFrame) -> pd.Series:
        if df.empty:
            return pd.Series(dtype=float)
        d = df.assign(day=pd.to_datetime(df["funding_time"], utc=True).dt.tz_convert("UTC")
                      .dt.date, ann=df["rate"] * 24.0 / df["interval_hours"] * 365.0)
        return d.groupby("day")["ann"].mean().sort_index()

    bn = daily(funding[(funding["venue"] == "binance") & (funding["symbol"] == f"{asset}USDT")])
    db = daily(funding[(funding["venue"] == "deribit")
                       & (funding["symbol"] == f"{asset}-PERPETUAL")])
    if db.empty:
        return bn
    both = pd.concat([bn.rename("bn"), db.rename("db")], axis=1).dropna()
    offset = float((both["bn"] - both["db"]).tail(DERIBIT_OFFSET_WINDOW).median()) \
        if not both.empty else 0.0
    filled = (db + offset)[~db.index.isin(bn.index)]
    # only fill after Binance history ends (the month not yet archived) or where it has gaps
    return pd.concat([bn, filled]).sort_index()


def skew_series(skew: pd.DataFrame, currency: str) -> pd.Series:
    s = skew[skew["currency"] == currency].copy()
    if s.empty:
        return pd.Series(dtype=float)
    s["day"] = _day(s["as_of"])
    s["pref"] = (s["method"] != "book_mark").astype(int)
    s = s.sort_values(["day", "pref", "as_of"]).drop_duplicates("day", keep="first")
    return s.set_index("day")["rr25"].sort_index()


def build_features(store: Store, now: datetime | None = None) -> pd.DataFrame:
    """All feature columns from the cx_ tables. Empty frame when nothing is collected."""
    tables.ensure_tables(store)
    kl = tables.read(store, "SELECT market, symbol, close_time, close FROM cx_klines_daily "
                            "WHERE market IN ('spot','um','cm','um_premium') AND (symbol LIKE "
                            "'BTC%' OR symbol LIKE 'ETH%')")
    fu = tables.read(store, "SELECT * FROM cx_funding")
    sk = tables.read(store, "SELECT * FROM cx_options_skew")
    dv = tables.read(store, "SELECT currency, close_time, close FROM cx_dvol_daily")
    oi = tables.read(store, "SELECT symbol, day, oi_value FROM cx_open_interest")
    feats = compute_features(kl, fu, sk, dv, oi)
    # a day still in progress (partial funding, a live skew snapshot) is not a closed row yet
    cutoff = pd.Timestamp(now or datetime.now(UTC))
    return feats[feats["available_at"] <= cutoff].reset_index(drop=True)


def compute_features(kl: pd.DataFrame, fu: pd.DataFrame, sk: pd.DataFrame, dv: pd.DataFrame,
                     oi: pd.DataFrame) -> pd.DataFrame:
    cols: dict[str, pd.Series] = {}
    for a in ASSETS:
        lo = a.lower()
        if not kl.empty:
            cols[f"{lo}_basis_ann"] = basis_series(kl, a)
            prem = kl[(kl["market"] == "um_premium") & (kl["symbol"] == f"{a}USDT")]
            if not prem.empty:
                cols[f"{lo}_premium"] = prem.assign(day=_day(prem["close_time"])).set_index(
                    "day")["close"]
        if not fu.empty:
            cols[f"{lo}_funding_ann"] = funding_series(fu, a)
        if not sk.empty:
            cols[f"{lo}_rr25"] = skew_series(sk, a)
        if not dv.empty:
            d = dv[dv["currency"] == a]
            cols[f"{lo}_dvol"] = d.assign(day=_day(d["close_time"])).set_index("day")["close"]
        if not oi.empty:
            o = oi[oi["symbol"] == f"{a}USDT"]
            cols[f"{lo}_oi_value"] = o.set_index("day")["oi_value"]
    # inputs index by datetime.date or (from DuckDB DATE columns) Timestamp: unify first
    cols = {k: v.set_axis(pd.to_datetime(pd.Index(v.index)).normalize()) for k, v in cols.items()
            if len(v)}
    cols = {k: v[~v.index.duplicated(keep="last")] for k, v in cols.items()}
    if not cols:
        return pd.DataFrame(columns=tables.FEATURE_COLUMNS)
    df = pd.concat(cols, axis=1).sort_index()
    df.index.name = "day"
    df = df.reset_index()
    df["day"] = pd.to_datetime(df["day"]).dt.date
    df["available_at"] = pd.to_datetime(df["day"]).dt.tz_localize("UTC") + pd.Timedelta(days=1)
    for c in tables.FEATURE_COLUMNS:
        if c not in df.columns:
            df[c] = np.nan
    return df[tables.FEATURE_COLUMNS]


def store_features(store: Store, df: pd.DataFrame) -> int:
    return tables.upsert(store, "cx_market_features", df)
