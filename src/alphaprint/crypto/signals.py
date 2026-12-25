"""Crypto signals S7 (token-unlock veto) and S8 (market-wide crash-risk throttle).

S7, unlocks (veto, per altcoin)
    Evidence: Keyrock studied 16,000+ unlocks across 40 tokens: about 90% saw negative price
    pressure; team unlocks were worst (median about -25%), with declines starting more than 30
    days ahead and accelerating in the final week; prices stabilised about 14 days after;
    ecosystem-development unlocks were the only positive category (+1.18%). Vendor research, no
    significance tests.
    Rule: for each token and date, sum the team and investor rows that were public at the time
    (known_since, not yet superseded). If the sum is at least `min_pct_supply` percent of total
    supply, veto the token from `pre_days` (30) before the unlock until `post_days` (14) after.
    The veto starts no earlier than the day after the schedule became public and ends early if
    an announcement superseded the row. Overlapping windows of one token are merged.

S8, crash-risk throttle (market-wide)
    Evidence: BIS WP 1087 (Schmeling, Schrimpf & Todorov, "Crypto carry"): futures carry averages
    over 10% a year, reaches 60%, and high carry predicts crashes; carry Sharpe turned negative
    in 2025 (arXiv 2510.14435), funding predicts only at <= 8 hours (6.1M settlements), and the
    predictive power of options skew weakened after the January 2024 ETF approvals (SMU 2026).
    Hence a throttle on exposure, never an entry trigger. Thresholds are set a priori from those
    sources, not fitted:
      carry   = max(BTC, ETH) 7-day mean annualised quarterly basis
                score 0 at 15% a year, 1 at 40% (BIS: average >10%, peaks 60%)
      funding = max(BTC, ETH) 7-day mean annualised perpetual funding
                score 0 at 20% a year, 1 at 50% (Binance's neutral rate is ~11% a year)
      skew    = BTC 3-day mean 30-day 25-delta risk reversal (ETH if BTC missing)
                score 0 at -5 vol points, 1 at -15 (the Feb 2026 low was -19.3);
                weighted 2/3 because its evidence has decayed
      risk = max(scores); strength = 1 - max_cut * risk, max_cut 0.75 (strength 0.25..1).
    Strength is the allowed fraction of gross crypto exposure. One output per day with a cut
    of at least 1%; each expires 36 hours after its as_of (the next day's replaces it).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd

from alphaprint.core.models import AssetClass, SignalKind, SignalOutput

S7_CODE = "S7"
S8_CODE = "S8"


def _utc_midnight(d: date) -> datetime:
    return datetime(d.year, d.month, d.day, tzinfo=UTC)


# --------------------------------------------------------------------------------------------
# S7
# --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class S7Params:
    min_pct_supply: float = 1.0
    categories: tuple[str, ...] = ("team", "investor")
    pre_days: int = 30
    post_days: int = 14


def unlock_windows(unlocks: pd.DataFrame, params: S7Params = S7Params()) -> pd.DataFrame:
    """One row per qualifying unlock: token, unlock date, pct, start, end, event_ids."""
    df = unlocks[unlocks["category"].isin(params.categories)].copy()
    if df.empty:
        return pd.DataFrame(columns=["token", "date", "pct", "start", "end", "event_ids",
                                     "categories"])
    df["sup_key"] = df["superseded_on"].map(lambda v: v.isoformat() if v else "")
    g = df.groupby(["token", "date", "known_since", "sup_key"], as_index=False).agg(
        pct=("pct_supply", "sum"), event_ids=("event_id", list),
        categories=("category", lambda c: ",".join(sorted(set(c)))))
    g = g[g["pct"] >= params.min_pct_supply]
    rows = []
    for r in g.itertuples(index=False):
        start = max(_utc_midnight(r.date) - timedelta(days=params.pre_days),
                    _utc_midnight(r.known_since) + timedelta(days=1))
        end = _utc_midnight(r.date) + timedelta(days=params.post_days)
        if r.sup_key:
            end = min(end, _utc_midnight(date.fromisoformat(r.sup_key)))
        if start < end:
            rows.append({"token": r.token, "date": r.date, "pct": float(r.pct), "start": start,
                         "end": end, "event_ids": list(r.event_ids),
                         "categories": r.categories})
    return pd.DataFrame(rows, columns=["token", "date", "pct", "start", "end", "event_ids",
                                       "categories"])


def run_s7(unlocks: pd.DataFrame, start: date, end: date,
           params: S7Params = S7Params()) -> list[SignalOutput]:
    """Veto outputs whose windows overlap [start, end] (UTC days), merged per token."""
    w = unlock_windows(unlocks, params)
    lo, hi = _utc_midnight(start), _utc_midnight(end) + timedelta(days=1)
    w = w[(w["end"] > lo) & (w["start"] < hi)]
    out: list[SignalOutput] = []
    for token, grp in w.sort_values(["token", "start"]).groupby("token"):
        cur: dict | None = None
        for r in grp.itertuples(index=False):
            if cur is not None and r.start <= cur["end"]:
                cur["end"] = max(cur["end"], r.end)
                cur["ids"] += r.event_ids
                cur["unlocks"].append((r.date, r.pct, r.categories))
                continue
            if cur is not None:
                out.append(_s7_output(token, cur))
            cur = {"start": r.start, "end": r.end, "ids": list(r.event_ids),
                   "unlocks": [(r.date, r.pct, r.categories)]}
        if cur is not None:
            out.append(_s7_output(token, cur))
    return out


def _s7_output(token: str, cur: dict) -> SignalOutput:
    first, last = cur["unlocks"][0], cur["unlocks"][-1]
    big = max(cur["unlocks"], key=lambda u: u[1])
    if len(cur["unlocks"]) == 1:
        reason = f"{first[2]} unlock of {first[1]:.2f}% of supply on {first[0]}"
    else:
        reason = (f"{len(cur['unlocks'])} {first[2]} unlocks {first[0]}..{last[0]}, largest "
                  f"{big[1]:.2f}% of supply on {big[0]}")
    return SignalOutput(signal_code=S7_CODE, kind=SignalKind.VETO, as_of=cur["start"],
                        reason=reason, symbol=token, strength=1.0, expires_at=cur["end"],
                        event_ids=sorted(set(cur["ids"])), asset_class=AssetClass.CRYPTO)


# --------------------------------------------------------------------------------------------
# S8
# --------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class S8Params:
    carry_lo: float = 0.15
    carry_hi: float = 0.40
    funding_lo: float = 0.20
    funding_hi: float = 0.50
    skew_lo: float = -5.0  # vol points; score 0 here
    skew_hi: float = -15.0  # score 1 here
    skew_weight: float = 2.0 / 3.0
    max_cut: float = 0.75
    carry_window: int = 7
    skew_window: int = 3
    expiry_hours: int = 36
    min_cut: float = 0.01  # emit only cuts of at least 1% of exposure


def _ramp(x: pd.Series, lo: float, hi: float) -> pd.Series:
    return ((x - lo) / (hi - lo)).clip(0.0, 1.0)


def s8_frame(features: pd.DataFrame, params: S8Params = S8Params()) -> pd.DataFrame:
    """Daily S8 inputs, scores and strength (index: day)."""
    if features.empty:
        return pd.DataFrame(columns=["available_at", "carry", "funding", "skew", "s_carry",
                                     "s_funding", "s_skew", "risk", "strength"])
    f = features.copy()
    f["day"] = pd.to_datetime(f["day"])
    f = f.set_index("day").sort_index()
    full = pd.date_range(f.index.min(), f.index.max(), freq="D")
    f = f.reindex(full)
    f["available_at"] = f.index.tz_localize("UTC") + pd.Timedelta(days=1)
    w, ws = params.carry_window, params.skew_window
    carry = pd.concat([f["btc_basis_ann"].rolling(w, min_periods=3).mean(),
                       f["eth_basis_ann"].rolling(w, min_periods=3).mean()], axis=1).max(axis=1)
    funding = pd.concat([f["btc_funding_ann"].rolling(w, min_periods=3).mean(),
                         f["eth_funding_ann"].rolling(w, min_periods=3).mean()],
                        axis=1).max(axis=1)
    rr = f["btc_rr25"].where(f["btc_rr25"].notna(), f["eth_rr25"])
    skew = rr.rolling(ws, min_periods=1).mean()
    out = pd.DataFrame({"available_at": f["available_at"], "carry": carry, "funding": funding,
                        "skew": skew})
    out["s_carry"] = _ramp(out["carry"], params.carry_lo, params.carry_hi)
    out["s_funding"] = _ramp(out["funding"], params.funding_lo, params.funding_hi)
    out["s_skew"] = _ramp(-out["skew"], -params.skew_lo, -params.skew_hi) * params.skew_weight
    scores = out[["s_carry", "s_funding", "s_skew"]]
    out["risk"] = scores.max(axis=1, skipna=True)
    out["strength"] = 1.0 - params.max_cut * out["risk"].fillna(0.0)
    out.loc[scores.isna().all(axis=1), "strength"] = np.nan  # no data: no opinion
    out.index.name = "day"
    return out


def run_s8(features: pd.DataFrame, start: date, end: date,
           params: S8Params = S8Params()) -> list[SignalOutput]:
    fr = s8_frame(features, params)
    if fr.empty:
        return []
    fr = fr[(fr.index >= pd.Timestamp(start)) & (fr.index <= pd.Timestamp(end))]
    out = []
    for r in fr.itertuples():
        strength = float(r.strength)
        if not np.isfinite(strength) or strength > 1.0 - params.min_cut:
            continue
        parts = []
        for name, score, val, fmt in (("carry", r.s_carry, r.carry, "{:.0%}"),
                                      ("funding", r.s_funding, r.funding, "{:.0%}"),
                                      ("skew", r.s_skew, r.skew, "{:+.1f}")):
            if np.isfinite(float(score)) and float(score) > 0:
                parts.append(f"{name} {fmt.format(float(val))} (score {float(score):.2f})")
        as_of = pd.Timestamp(r.available_at).to_pydatetime()
        out.append(SignalOutput(
            signal_code=S8_CODE, kind=SignalKind.THROTTLE, as_of=as_of,
            reason=f"{r.Index:%Y-%m-%d}: " + "; ".join(parts), strength=round(strength, 4),
            expires_at=as_of + timedelta(hours=params.expiry_hours),
            asset_class=AssetClass.CRYPTO))
    return out
