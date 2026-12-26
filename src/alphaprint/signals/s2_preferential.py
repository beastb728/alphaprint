"""S2 promoter preferential allotments in small, low-volatility stocks (long trigger).

Fires on the first public notice of an allotment (board approval or EGM notice) that includes
promoter allottees, when the stock is small and has low volatility, where the NSE-NYU study found
+2.1-2.2% over days -5 to +5 and +3.2% over days -21 to +21. A later stage of the same allotment
does not fire again.
"""

from __future__ import annotations

from datetime import timedelta

import pandas as pd

from alphaprint.core.models import EventType, SignalKind, SignalOutput
from alphaprint.signals.base import PitEvents, RunContext, dedupe, in_run, make_output, norm, num
from alphaprint.signals.features import daily_vol, liquidity, market_cap_cr, pledge_creations

PREF_DEDUPE_FIELDS = ("stage", "shares", "price")


def promoter_share(payload: dict) -> float:
    """Fraction of the allotment going to promoters (by shares when given, else by count)."""
    allottees = [a for a in (payload or {}).get("allottees") or [] if isinstance(a, dict)]
    if not allottees:
        return 0.0
    promo = [a for a in allottees if norm(a.get("category")) == "promoter"]
    shares = [num(a.get("shares")) for a in allottees]
    if all(s is not None for s in shares) and sum(shares) > 0:
        return sum(num(a.get("shares")) for a in promo) / sum(shares)
    return len(promo) / len(allottees)


def is_warrant(payload: dict) -> bool:
    payload = payload or {}
    if norm(payload.get("instrument")) == "warrant":
        return True
    return any(norm(a.get("instrument")) == "warrant"
               for a in payload.get("allottees") or [] if isinstance(a, dict))


class S2PreferentialAllotment:
    code = "S2"
    name = "Promoter preferential allotment"

    def run(self, ctx: RunContext) -> list[SignalOutput]:
        p = ctx.params.s2
        lp = ctx.params.liquidity
        reach = max(p.dedupe_cal_days, p.pledge_lookback_cal_days, 730)
        prefs = ctx.events([EventType.PREFERENTIAL_ALLOTMENT], lookback_cal_days=reach)
        insiders = ctx.events([EventType.INSIDER_TRADE], lookback_cal_days=reach)
        pledges = ctx.events([EventType.PLEDGE], lookback_cal_days=reach)
        if not len(prefs):
            return []
        promo = prefs.df[prefs.df["payload"].map(lambda pl: promoter_share(pl) > 0)]
        promo = PitEvents(dedupe(promo, PREF_DEDUPE_FIELDS), ctx.resolver)

        outputs: list[SignalOutput] = []
        trig = promo.triggers(ctx.start, ctx.end)
        for _, ev in trig.iterrows():
            if norm(ev["payload"].get("stage")) not in p.stages:
                continue
            key, as_of = ev["key"], ev["fpa"]
            earlier = promo.visible(as_of, key=key,
                                    since=as_of - timedelta(days=p.dedupe_cal_days))
            before = (earlier["fpa"] < as_of) | (earlier["event_id"] < ev["event_id"])
            if before.any():
                continue  # an earlier notice of this allotment already fired (or was screened)
            if p.apply_pledge_guard and not pledge_creations(
                    pledges, insiders, key, as_of, p.pledge_lookback_cal_days).empty:
                continue
            bars = ctx.bars(key, as_of)
            liq = liquidity(ctx, bars, lp, as_of)
            if not liq.ok:
                continue
            vol = daily_vol(bars, p.vol_window)
            if vol is None:
                if p.require_price_history:
                    continue
            elif vol > p.max_daily_vol:
                continue
            evidence = pd.concat([insiders.visible(as_of, key=key), ev.to_frame().T])
            mcap = ctx.market_cap_cr(key, as_of, liq.last_raw_close)
            if mcap is None:
                mcap = market_cap_cr(evidence, liq.last_raw_close)
            if mcap is not None:
                if mcap > p.max_market_cap_cr:
                    continue
                small_score = 1.0 - min(1.0, mcap / p.max_market_cap_cr) * 0.5
            else:
                if (liq.median_value_inr or 0.0) > p.max_adv_inr:
                    continue
                small_score = 1.0 - min(1.0, (liq.median_value_inr or 0.0) / p.max_adv_inr) * 0.5

            share = promoter_share(ev["payload"])
            warrant = is_warrant(ev["payload"])
            low_vol_score = 1.0 - min(1.0, (vol or p.max_daily_vol) / p.max_daily_vol) * 0.5
            strength = (p.base_strength + p.w_owner_manager * float(share >= 0.5)
                        + p.w_low_vol * low_vol_score + p.w_small * small_score
                        - p.warrant_penalty * float(warrant))
            parts = [(f"preferential {norm(ev['payload'].get('stage'))}: promoters take "
                     f"{share:.0%}{' (warrants)' if warrant else ''}")]
            if vol is not None:
                parts.append(f"daily vol {vol:.1%}")
            parts.append(f"mcap ~Rs{mcap:,.0f}cr" if mcap is not None
                         else f"median value Rs{(liq.median_value_inr or 0) / 1e7:.2f}cr/day")
            outputs.append(make_output(
                code=self.code, kind=SignalKind.LONG_ENTRY, as_of=as_of,
                reason="; ".join(parts), key=key, ctx=ctx, used=ev,
                strength=strength, hold_days=p.hold_days))
        return in_run(ctx, outputs)
