"""S5 rating default, issuer-not-cooperating, multi-notch downgrade (veto and exit).

Indian studies find negative abnormal returns before downgrades, and in small and mid caps the
lender-driven actions lead the price (Gensol: CARE cut to D six weeks before SEBI's order, on the
way to an ~89% fall). Each qualifying action vetoes the stock for `veto_days` trading days and,
by default, also emits an explicit exit. A second agency following days later issues a new veto.
"""

from __future__ import annotations

from alphaprint.core.models import EventType, SignalKind, SignalOutput
from alphaprint.signals.base import RunContext, close_of, dedupe, in_run, make_output, norm, num
from alphaprint.signals.params import S5Params
from alphaprint.signals.ratings import (
    NOT_COOPERATING,
    falls_below_investment_grade,
    is_default,
    notches_down,
)

RATING_DEDUPE_FIELDS = ("agency", "action", "new_rating", "instrument")


def classify(payload: dict, p: S5Params) -> tuple[str, float] | None:
    """('default'|'issuer_not_cooperating'|'downgrade_Nn'|'junk', strength) or None."""
    payload = payload or {}
    action = norm(payload.get("action"))
    new, old = payload.get("new_rating"), payload.get("old_rating")
    if action == "default" or is_default(new):
        return ("default", p.default_strength) if "default" in p.actions else None
    if action == "issuer_not_cooperating" or (
            isinstance(new, str) and NOT_COOPERATING.search(new.upper())):
        if "issuer_not_cooperating" not in p.actions:
            return None
        return "issuer_not_cooperating", p.not_cooperating_strength
    given = num(payload.get("notches"))
    n = int(abs(given)) if given is not None and action == "downgrade" else notches_down(old, new)
    if n is not None and n >= p.min_downgrade_notches and action in ("downgrade", "", "other"):
        return f"downgrade {n} notches", min(1.0, p.notch_strength_base + p.notch_strength_step * n)
    if p.veto_below_investment_grade and action == "downgrade" and \
            falls_below_investment_grade(old, new):
        return "downgrade below investment grade", p.junk_strength
    return None


class S5Ratings:
    code = "S5"
    name = "Rating default / INC / multi-notch downgrade"

    def run(self, ctx: RunContext) -> list[SignalOutput]:
        p = ctx.params.s5
        raw = ctx.events([EventType.RATING_ACTION], lookback_cal_days=0)
        if not len(raw):
            return []
        actions = dedupe(raw.df, RATING_DEDUPE_FIELDS)
        actions = actions.assign(_cls=[classify(pl, p) for pl in actions["payload"]])
        actions = actions[actions["_cls"].notna()]
        if actions.empty:
            return []
        actions = actions.assign(_day=[t.date() for t in actions["fpa"]])

        outputs: list[SignalOutput] = []
        for (key, _day), group in actions.groupby(["key", "_day"], sort=False):
            as_of = group["fpa"].iloc[0]
            used = group[group["fpa"] <= as_of]
            labels = [c[0] for c in used["_cls"]]
            strength = max(c[1] for c in used["_cls"])
            agencies = sorted({norm(pl.get("agency")) for pl in used["payload"]})
            rating = used["payload"].iloc[0].get("new_rating")
            reason = f"{', '.join(dict.fromkeys(labels))} by {', '.join(agencies)} (now {rating})"
            try:
                expires = close_of(ctx.shift_trading_day(as_of.date(), p.veto_days))
            except ValueError:
                continue
            outputs.append(make_output(code=self.code, kind=SignalKind.VETO, as_of=as_of,
                                       reason=reason, key=key, ctx=ctx, used=used,
                                       strength=strength, expires_at=expires))
            if p.emit_exit:
                outputs.append(make_output(code=self.code, kind=SignalKind.EXIT, as_of=as_of,
                                           reason=reason, key=key, ctx=ctx, used=used,
                                           strength=strength))
        return in_run(ctx, outputs)
