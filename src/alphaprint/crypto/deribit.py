"""Deribit public API (no key): DVOL, perpetual funding and a 25-delta risk-reversal proxy.

Endpoints (https://www.deribit.com/api/v2/public/..., history.deribit.com for archived trades):
- get_volatility_index_data: DVOL daily candles, BTC and ETH, from 2021-03-24.
- get_funding_rate_history: hourly funding of BTC-PERPETUAL / ETH-PERPETUAL. Used to fill the
  current month, which the Binance archive publishes only after the month ends.
- get_book_summary_by_currency (kind=option): the live chain with mark IVs. `collect` turns it
  into a 30-day 25-delta risk reversal (method `book_mark`).
- get_last_trades_by_currency_and_time on history.deribit.com: archived option trades, kept
  only from about December 2024. `backfill` samples the last hour of each UTC day (the last
  four hours when that hour is thin) and builds a cruder proxy (methods `trades_1h`,
  `trades_4h`).

Risk reversal: RR25 = IV(25-delta call) - IV(25-delta put), in vol points. Negative means puts
are bid over calls (crash insurance is expensive).

Point-in-time: DVOL candles are usable from open_time + 1 day; skew estimates from the end of
their sampling window; funding from its timestamp.
"""

from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd

from alphaprint.core.store import Store
from alphaprint.core.timeutil import require_aware
from alphaprint.crypto import tables
from alphaprint.crypto.rawio import RawFetcher

API = "https://www.deribit.com/api/v2/public"
HISTORY_API = "https://history.deribit.com/api/v2/public"
SRC = "deribit"
DVOL_START = date(2021, 3, 24)
TRADES_START = date(2024, 12, 1)  # the history host keeps option trades from about here
DAY = timedelta(days=1)
TENOR_DAYS = 30.0
_MONTHS = {m: i for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"], 1)}
_OPT_RE = re.compile(r"^([A-Z]+)-(\d{1,2})([A-Z]{3})(\d{2})-([\d.d]+)-([CP])$")


# --------------------------------------------------------------------------------------------
# Option maths
# --------------------------------------------------------------------------------------------
def parse_instrument(name: str) -> tuple[str, datetime, float, str] | None:
    """BTC-27DEC24-100000-C -> ("BTC", 2024-12-27 08:00 UTC, 100000.0, "C")."""
    m = _OPT_RE.match(name)
    if not m:
        return None
    cur, day, mon, yy, strike, cp = m.groups()
    if mon not in _MONTHS:
        return None
    expiry = datetime(2000 + int(yy), _MONTHS[mon], int(day), 8, 0, tzinfo=UTC)
    return cur, expiry, float(strike.replace("d", ".")), cp


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def call_delta(forward: float, strike: float, iv_pct: float, years: float) -> float:
    """Black-76 call delta (undiscounted) with IV in percent."""
    if forward <= 0 or strike <= 0 or iv_pct <= 0 or years <= 0:
        return float("nan")
    sigma = iv_pct / 100.0
    d1 = (math.log(forward / strike) + 0.5 * sigma * sigma * years) / (sigma * math.sqrt(years))
    return _norm_cdf(d1)


def _interp(xs: np.ndarray, ys: np.ndarray, x: float) -> float:
    order = np.argsort(xs)
    xs, ys = xs[order], ys[order]
    if len(xs) < 2 or x < xs[0] or x > xs[-1]:
        return float("nan")
    return float(np.interp(x, xs, ys))


def expiry_rr(points: pd.DataFrame) -> dict[str, float]:
    """IVs at 25-delta call, 50-delta and 25-delta put for one expiry.

    `points` has columns cdelta (call delta of the strike) and iv. Each strike is represented
    by its out-of-the-money option, so call delta runs from near 0 (far OTM calls) to near 1
    (far OTM puts). A 25-delta put is call delta 0.75.
    """
    pts = points.dropna(subset=["cdelta", "iv"])
    pts = pts[(pts["cdelta"] > 0.02) & (pts["cdelta"] < 0.98)]
    pts = pts.groupby("cdelta", as_index=False)["iv"].mean()
    xs, ys = pts["cdelta"].to_numpy(), pts["iv"].to_numpy()
    c25, atm, p25 = _interp(xs, ys, 0.25), _interp(xs, ys, 0.50), _interp(xs, ys, 0.75)
    return {"iv_call25": c25, "atm_iv": atm, "iv_put25": p25, "rr25": c25 - p25}


def skew_from_book(rows: list[dict], as_of: datetime,
                   tenor_days: float = TENOR_DAYS) -> dict[str, float] | None:
    """Constant-tenor RR25 from a live chain (get_book_summary_by_currency rows)."""
    require_aware(as_of, "as_of")
    recs = []
    for r in rows:
        parsed = parse_instrument(r.get("instrument_name", ""))
        if not parsed or r.get("mark_iv") in (None, 0):
            continue
        _, expiry, strike, cp = parsed
        fwd = float(r.get("underlying_price") or 0)
        years = (expiry - as_of).total_seconds() / (365 * 86400)
        if years <= 2 / 365 or fwd <= 0:
            continue
        otm = (cp == "C" and strike >= fwd) or (cp == "P" and strike < fwd)
        if not otm:
            continue
        recs.append({"expiry": expiry, "years": years, "fwd": fwd, "iv": float(r["mark_iv"]),
                     "cdelta": call_delta(fwd, strike, float(r["mark_iv"]), years)})
    if not recs:
        return None
    df = pd.DataFrame(recs)
    per = []
    for expiry, g in df.groupby("expiry"):
        est = expiry_rr(g)
        if not math.isnan(est["rr25"]):
            per.append({"days": g["years"].iloc[0] * 365, "fwd": g["fwd"].median(), **est,
                        "n_calls": int((g["cdelta"] < 0.5).sum()),
                        "n_puts": int((g["cdelta"] >= 0.5).sum())})
    if not per:
        return None
    pe = pd.DataFrame(per).sort_values("days")
    lo, hi = pe[pe["days"] <= tenor_days], pe[pe["days"] > tenor_days]
    if lo.empty or hi.empty:
        row = pe.iloc[(pe["days"] - tenor_days).abs().argmin()]
        out = {k: float(row[k]) for k in ("rr25", "iv_call25", "iv_put25", "atm_iv")}
        out["tenor_days"] = float(row["days"])
    else:
        a, b = lo.iloc[-1], hi.iloc[0]
        w = (tenor_days - a["days"]) / (b["days"] - a["days"])
        out = {k: float(a[k] + w * (b[k] - a[k]))
               for k in ("rr25", "iv_call25", "iv_put25", "atm_iv")}
        out["tenor_days"] = tenor_days
    out["n_calls"] = int(pe["n_calls"].sum())
    out["n_puts"] = int(pe["n_puts"].sum())
    out["underlying"] = float(pe["fwd"].iloc[0])
    return out


def _weighted_median(values: np.ndarray, weights: np.ndarray) -> float:
    if len(values) == 0:
        return float("nan")
    order = np.argsort(values)
    v, w = values[order], weights[order]
    c = np.cumsum(w)
    return float(v[np.searchsorted(c, c[-1] / 2.0)])


def skew_from_trades(trades: list[dict], min_days: float = 10, max_days: float = 60,
                     min_each: int = 5) -> dict[str, float] | None:
    """A cruder RR25 from archived option trades: size-weighted median IV of trades whose
    call delta is 0.15-0.35 (calls) and 0.65-0.85 (25-delta puts), expiries 10-60 days out.
    The forward is the trade's index price (ignores the futures basis; a small delta error)."""
    recs = []
    for t in trades:
        parsed = parse_instrument(t.get("instrument_name", ""))
        if not parsed or not t.get("iv"):
            continue
        _, expiry, strike, _cp = parsed
        ts = datetime.fromtimestamp(t["timestamp"] / 1000, tz=UTC)
        days = (expiry - ts).total_seconds() / 86400
        if not (min_days <= days <= max_days):
            continue
        fwd = float(t.get("index_price") or 0)
        recs.append({"cdelta": call_delta(fwd, strike, float(t["iv"]), days / 365),
                     "iv": float(t["iv"]), "w": float(t.get("amount") or 1.0), "days": days,
                     "fwd": fwd})
    if not recs:
        return None
    df = pd.DataFrame(recs).dropna()
    calls = df[(df["cdelta"] >= 0.15) & (df["cdelta"] <= 0.35)]
    puts = df[(df["cdelta"] >= 0.65) & (df["cdelta"] <= 0.85)]
    atm = df[(df["cdelta"] >= 0.40) & (df["cdelta"] <= 0.60)]
    if len(calls) < min_each or len(puts) < min_each:
        return None
    c = _weighted_median(calls["iv"].to_numpy(), calls["w"].to_numpy())
    p = _weighted_median(puts["iv"].to_numpy(), puts["w"].to_numpy())
    a = _weighted_median(atm["iv"].to_numpy(), atm["w"].to_numpy()) if len(atm) else math.nan
    used = pd.concat([calls, puts])
    return {"rr25": c - p, "iv_call25": c, "iv_put25": p, "atm_iv": a,
            "tenor_days": float(used["days"].median()), "n_calls": len(calls),
            "n_puts": len(puts), "underlying": float(df["fwd"].median())}


# --------------------------------------------------------------------------------------------
# Parsers
# --------------------------------------------------------------------------------------------
def _result(content: bytes):
    data = json.loads(content)
    if "error" in data:
        raise ValueError(f"deribit error: {data['error']}")
    return data["result"]


def parse_dvol(content: bytes, currency: str, fetched_at: datetime) -> tuple[pd.DataFrame,
                                                                           int | None]:
    """DVOL candles (closed ones only) and the continuation timestamp for older pages."""
    res = _result(content)
    rows = res.get("data") or []
    df = pd.DataFrame(rows, columns=["t", "open", "high", "low", "close"])
    if df.empty:
        return pd.DataFrame(columns=tables.DVOL_COLUMNS), res.get("continuation")
    df["open_time"] = pd.to_datetime(df["t"], unit="ms", utc=True)
    df["close_time"] = df["open_time"] + pd.Timedelta(days=1)
    df["currency"] = currency
    df = df[df["close_time"] <= pd.Timestamp(fetched_at)]
    return df[tables.DVOL_COLUMNS], res.get("continuation")


def parse_funding(content: bytes, instrument: str) -> pd.DataFrame:
    rows = _result(content) or []
    df = pd.DataFrame(rows)
    if df.empty:
        return pd.DataFrame(columns=tables.FUNDING_COLUMNS)
    return pd.DataFrame({
        "venue": "deribit", "symbol": instrument,
        "funding_time": pd.to_datetime(df["timestamp"], unit="ms", utc=True),
        "interval_hours": 1.0, "rate": pd.to_numeric(df["interest_1h"], errors="coerce"),
    }).dropna(subset=["rate"])


def parse_trades(content: bytes) -> tuple[list[dict], bool]:
    res = _result(content)
    return list(res.get("trades") or []), bool(res.get("has_more"))


# --------------------------------------------------------------------------------------------
# Collector
# --------------------------------------------------------------------------------------------
class DeribitCollector:
    def __init__(self, store: Store, raw: RawFetcher, log: Callable[[str], None] = print):
        self.store = store
        self.raw = raw
        self.log = log
        tables.ensure_tables(store)

    def dvol(self, currency: str, start: date = DVOL_START) -> int:
        start_ms = int(datetime(start.year, start.month, start.day, tzinfo=UTC).timestamp() * 1000)
        end_ms = int(datetime.now(UTC).timestamp() * 1000)
        written, page = 0, 0
        while end_ms > start_ms and page < 20:
            got = self.raw.get(SRC, f"dvol_{currency}_{start_ms}_{end_ms}",
                               f"{API}/get_volatility_index_data", "json",
                               params={"currency": currency, "start_timestamp": start_ms,
                                       "end_timestamp": end_ms, "resolution": "1D"})
            if got.content is None:
                break
            df, cont = parse_dvol(got.content, currency, got.fetched_at)
            written += tables.upsert(self.store, "cx_dvol_daily", df)
            page += 1
            if not cont or cont >= end_ms:
                break
            end_ms = int(cont)
        return written

    def funding(self, currency: str, start: date = date(2020, 1, 1)) -> int:
        instrument = f"{currency}-PERPETUAL"
        cursor = datetime(start.year, start.month, start.day, tzinfo=UTC)
        now = datetime.now(UTC)
        written = 0
        while cursor < now:
            end = min(cursor + timedelta(days=30), now)
            s, e = int(cursor.timestamp() * 1000), int(end.timestamp() * 1000)
            complete = end < now - DAY
            got = self.raw.get(SRC, f"funding_{instrument}_{s}_{e}",
                               f"{API}/get_funding_rate_history", "json",
                               params={"instrument_name": instrument, "start_timestamp": s,
                                       "end_timestamp": e}, reuse=complete)
            if got.content is not None:
                written += tables.upsert(self.store, "cx_funding",
                                         parse_funding(got.content, instrument))
            cursor = end
        return written

    def skew_live(self, currency: str) -> dict | None:
        """Snapshot the live option chain and store a 30-day RR25 (method book_mark)."""
        got = self.raw.get(SRC, f"book_{currency}_option", f"{API}/get_book_summary_by_currency",
                           "json", params={"currency": currency, "kind": "option"})
        if got.content is None:
            return None
        rows = _result(got.content)
        est = skew_from_book(rows, got.fetched_at)
        if est is None:
            return None
        row = {"currency": currency, "as_of": pd.Timestamp(got.fetched_at),
               "method": "book_mark", **est}
        tables.upsert(self.store, "cx_options_skew", pd.DataFrame([row]))
        return row

    def skew_history(self, currency: str, start: date = TRADES_START,
                     end: date | None = None, refresh: bool = False) -> int:
        """For each UTC day, option trades from 23:00 to 24:00 -> RR25 proxy (`trades_1h`); if
        that hour is too thin, 20:00 to 24:00 (`trades_4h`). Windows end at the day's close.
        refresh=True recomputes every day (archived windows are re-read from raw files)."""
        end = end or (datetime.now(UTC) - DAY).date()
        have: set[date] = set()
        if not refresh:
            rows = self.store.con.execute(
                "SELECT as_of FROM cx_options_skew WHERE currency=? AND method LIKE 'trades%'",
                [currency]).fetchall()
            have = {(pd.Timestamp(r[0]).tz_convert("UTC") - pd.Timedelta(seconds=1)).date()
                    for r in rows}
        written, d = 0, start
        while d <= end:
            if d not in have:
                written += self._skew_day(currency, d)
            d += DAY
        return written

    def _trades(self, currency: str, w_start: datetime, w_end: datetime) -> list[dict]:
        s, e = int(w_start.timestamp() * 1000), int(w_end.timestamp() * 1000)
        trades: list[dict] = []
        for page in range(8):
            got = self.raw.get(SRC, f"trades_{currency}_option_{s}_{e}_p{page}",
                               f"{HISTORY_API}/get_last_trades_by_currency_and_time", "json",
                               params={"currency": currency, "kind": "option",
                                       "start_timestamp": s, "end_timestamp": e,
                                       "count": 1000, "sorting": "asc"}, reuse=True)
            if got.content is None:
                break
            batch, more = parse_trades(got.content)
            trades += batch
            if not more or not batch:
                break
            s = int(batch[-1]["timestamp"]) + 1
        return trades

    def _skew_day(self, currency: str, d: date) -> int:
        w_end = datetime(d.year, d.month, d.day, tzinfo=UTC) + DAY
        trades = self._trades(currency, w_end - timedelta(hours=1), w_end)
        method, est = "trades_1h", skew_from_trades(trades)
        if est is None:
            trades += self._trades(currency, w_end - timedelta(hours=4),
                                   w_end - timedelta(hours=1))
            method, est = "trades_4h", skew_from_trades(trades)
        self.store.con.execute(
            "DELETE FROM cx_options_skew WHERE currency=? AND as_of=? AND method LIKE 'trades%'",
            [currency, w_end])
        if est is None:
            return 0
        row = {"currency": currency, "as_of": pd.Timestamp(w_end), "method": method, **est}
        return tables.upsert(self.store, "cx_options_skew", pd.DataFrame([row]))
