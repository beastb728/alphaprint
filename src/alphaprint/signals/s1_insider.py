"""S1 insider-commitment composite (core long engine).

Open-market buys (`mode=market`, `txn_type=buy`) by promoters, the promoter group, directors or
KMP, conditioned the way the Indian evidence says the drift is earned: after a prior fall, in
smaller stocks, with real money (at least Rs10 lakh), extra credit for a first buy in a year and
for several insiders buying together, no fresh pledge, and enough liquidity to trade.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import pandas as pd

from alphaprint.core.models import EventType, SignalKind, SignalOutput
from alphaprint.signals.base import (
    PitEvents,
    RunContext,
    dedupe,
    in_run,
    make_output,
    norm,
    num,
)
from alphaprint.signals.features import (
    high_ratio,
    liquidity,
    market_cap_cr,
    pledge_creations,
    trailing_return,
)
from alphaprint.signals.params import S1Params

INSIDER_DEDUPE_FIELDS = ("person_name", "txn_type", "mode", "quantity", "txn_from", "txn_to")


def qualifying_buys(df: pd.DataFrame, p: S1Params) -> pd.DataFrame:
    """Open-market buys by the chosen insider categories, with a positive value."""
    if df.empty:
        return df

    def ok(payload: dict) -> bool:
        payload = payload or {}
        value = num(payload.get("value_inr"))
        return (norm(payload.get("txn_type")) == "buy"
                and norm(payload.get("mode")) == "market"
                and norm(payload.get("person_category")) in p.categories
                and value is not None and value > 0)

    return df[df["payload"].map(ok)]


def _value(df: pd.DataFrame) -> float:
    return float(sum(num((pl or {}).get("value_inr")) or 0.0 for pl in df["payload"]))


def _insiders(df: pd.DataFrame) -> set[str]:
    return {norm((pl or {}).get("person_name")) for pl in df["payload"]}


class S1InsiderComposite:
    code = "S1"
    name = "Insider-commitment composite"

    def run(self, ctx: RunContext) -> list[SignalOutput]:
        p = ctx.params.s1
        lp = ctx.params.liquidity
        reach = max(p.first_buy_lookback_cal_days, p.cluster_window_cal_days,
                    p.pledge_lookback_cal_days) + p.warmup_cal_days
        insiders = ctx.events([EventType.INSIDER_TRADE], lookback_cal_days=reach)
        pledges = ctx.events([EventType.PLEDGE], lookback_cal_days=reach)
        buys = PitEvents(dedupe(qualifying_buys(insiders.df, p), INSIDER_DEDUPE_FIELDS),
                         ctx.resolver)
        if not len(buys):
            return []

        warm_start = ctx.start - timedelta(days=p.warmup_cal_days)
        trig = buys.triggers(warm_start, ctx.end)
        if trig.empty:
            return []
        trig = trig.assign(_day=[t.date() for t in trig["fpa"]])
        groups = sorted(trig.groupby(["key", "_day"], sort=False),
                        key=lambda kv: (max(kv[1]["fpa"]), kv[0][0]))

        kept: list[SignalOutput] = []
        last_by_key: dict[str, datetime] = {}
        for (key, _day), group in groups:
            group = group.drop(columns="_day")
            as_of = max(group["fpa"])
            prev = last_by_key.get(key)
            if prev is not None and as_of - prev < timedelta(days=p.rearm_cal_days):
                continue
            out = self._evaluate(ctx, p, lp, key, as_of, group, buys, insiders, pledges)
            if out is not None:
                last_by_key[key] = out.as_of
                kept.append(out)
        return in_run(ctx, kept)

    def _evaluate(self, ctx, p: S1Params, lp, key, as_of, group, buys, insiders, pledges):
        value = _value(group)
        if value < p.min_value_inr:
            return None
        if not pledge_creations(pledges, insiders, key, as_of, p.pledge_lookback_cal_days).empty:
            return None

        bars = ctx.bars(key, as_of)
        liq = liquidity(ctx, bars, lp, as_of)
        if not liq.ok:
            return None
        ret = trailing_return(bars, p.lookback_sessions)
        if ret is None:
            if p.require_price_history:
                return None
        elif ret > p.max_prior_return:
            return None

        mcap = market_cap_cr(insiders.visible(as_of, key=key), liq.last_raw_close)
        if mcap is not None and p.max_market_cap_cr is not None and mcap > p.max_market_cap_cr:
            return None

        group_ids = set(group["event_id"])
        prior = buys.visible(as_of, key=key,
                             since=as_of - timedelta(days=p.first_buy_lookback_cal_days))
        prior = prior[~prior["event_id"].isin(group_ids)]
        first_buy = prior.empty
        recent = buys.visible(as_of, key=key,
                              since=as_of - timedelta(days=p.cluster_window_cal_days))
        n_insiders = len(_insiders(recent) | _insiders(group))

        dd_score = min(1.0, max(0.0, -(ret or 0.0)) / p.full_drawdown)
        value_score = min(1.0, max(0.0, math.log10(value / p.min_value_inr)) / 2.0)
        cluster_score = (0.0 if n_insiders < p.cluster_min_insiders
                         else min(1.0, (n_insiders - 1) / 2.0))
        if mcap is not None:
            span = max(1.0, (p.max_market_cap_cr or p.small_cap_max_cr * 5) - p.small_cap_max_cr)
            size_score = 1.0 if mcap <= p.small_cap_max_cr else max(
                0.0, 1.0 - (mcap - p.small_cap_max_cr) / span)
        else:
            size_score = min(1.0, p.small_adv_inr / max(1.0, liq.median_value_inr or 1.0))
        hr = high_ratio(bars)
        tilt_score = min(1.0, max(0.0, 1.0 - hr) / p.value_tilt_full) if hr else 0.0
        strength = (p.base_strength + p.w_drawdown * dd_score + p.w_value * value_score
                    + p.w_first_buy * float(first_buy) + p.w_cluster * cluster_score
                    + p.w_size * size_score + p.w_value_tilt * tilt_score)

        cats = sorted({norm((pl or {}).get("person_category")) for pl in group["payload"]})
        parts = [f"{'/'.join(cats)} market buy Rs{value / 1e7:.2f}cr",
                 f"{n_insiders} insider(s) in {p.cluster_window_cal_days}d"]
        if ret is not None:
            parts.append(f"{p.lookback_sessions}-session return {ret:+.1%}")
        if first_buy:
            parts.append(f"first buy in {p.first_buy_lookback_cal_days}d")
        if mcap is not None:
            parts.append(f"mcap ~Rs{mcap:,.0f}cr")
        used = pd.concat([group, recent]).drop_duplicates("event_id")
        return make_output(code=self.code, kind=SignalKind.LONG_ENTRY, as_of=as_of,
                           reason="; ".join(parts), key=key, ctx=ctx, used=used,
                           strength=strength, hold_days=p.hold_days)
