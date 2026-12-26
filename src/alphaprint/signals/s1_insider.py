"""S1 insider buys (core long engine).

Open-market buys by any insider (promoters, directors, KMP, designated persons, relatives) in
companies worth Rs500-2,000 crore that trade at least Rs1 crore a day, skipping stocks that fell
more than 30% over the prior 63 sessions or have a fresh pledge. Held 60 trading days.

Evidence (reports/Which insider buys work.md): against stocks of the same size and prior return,
this rule earned +6.1% over 60 trading days in 2020-23, where it was chosen, and +2.9% in
2024-26, which it was not fitted to. The old "buy after a fall" gate lost money in both periods.
"""

from __future__ import annotations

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
    name = "Insider buys in small, tradeable companies"

    def run(self, ctx: RunContext) -> list[SignalOutput]:
        p = ctx.params.s1
        lp = ctx.params.liquidity
        reach = p.pledge_lookback_cal_days + p.warmup_cal_days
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
            out = self._evaluate(ctx, p, lp, key, as_of, group, insiders, pledges)
            if out is not None:
                last_by_key[key] = out.as_of
                kept.append(out)
        return in_run(ctx, kept)

    def _evaluate(self, ctx, p: S1Params, lp, key, as_of, group, insiders, pledges):
        value = _value(group)
        if value < p.min_value_inr:
            return None
        if not pledge_creations(pledges, insiders, key, as_of, p.pledge_lookback_cal_days).empty:
            return None

        bars = ctx.bars(key, as_of)
        liq = liquidity(ctx, bars, lp, as_of)
        if not liq.ok or (liq.median_value_inr or 0.0) < p.min_median_value_inr:
            return None
        ret = trailing_return(bars, p.lookback_sessions)
        if ret is None:
            if p.require_price_history:
                return None
        elif p.min_prior_return is not None and ret < p.min_prior_return:
            return None

        mcap = ctx.market_cap_cr(key, as_of, liq.last_raw_close)
        if mcap is None and p.estimate_market_cap:
            mcap = market_cap_cr(insiders.visible(as_of, key=key), liq.last_raw_close)
        if mcap is None:
            if p.require_market_cap:
                return None
        elif ((p.min_market_cap_cr is not None and mcap < p.min_market_cap_cr)
              or (p.max_market_cap_cr is not None and mcap > p.max_market_cap_cr)):
            return None

        cats = sorted({norm((pl or {}).get("person_category")) for pl in group["payload"]})
        non_promoter = any(c not in ("promoter", "promoter_group") for c in cats)
        strength = p.base_strength + p.w_non_promoter * float(non_promoter)

        parts = [f"{'/'.join(cats)} market buy Rs{value / 1e7:.2f}cr",
                 f"{len(_insiders(group))} insider(s)"]
        if ret is not None:
            parts.append(f"{p.lookback_sessions}-session return {ret:+.1%}")
        if mcap is not None:
            parts.append(f"mcap ~Rs{mcap:,.0f}cr")
        parts.append(f"median value Rs{(liq.median_value_inr or 0) / 1e7:.1f}cr/day")
        return make_output(code=self.code, kind=SignalKind.LONG_ENTRY, as_of=as_of,
                           reason="; ".join(parts), key=key, ctx=ctx, used=group,
                           strength=strength, hold_days=p.hold_days)
