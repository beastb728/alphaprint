"""S6 pledge creation or invocation, and appearance in a SEBI order (veto).

Heavy promoter pledging predicts crash risk (Kalia 2024; Chauhan, Mishra & Spahr 2021) and an
invocation is a forced sale. SEBI orders (interim orders on fund diversion, pump-and-dump cases)
mark scrips to stay away from; the orders arrive late, so they are a blacklist, not timing.
Pledges come from Reg 31 `pledge` events and from PIT `insider_trade` rows with a pledge txn.
"""

from __future__ import annotations

import pandas as pd

from alphaprint.core.models import EventType, SignalKind, SignalOutput
from alphaprint.signals.base import RunContext, close_of, dedupe, in_run, make_output, norm, num


def _pledge_kind(row: pd.Series, p) -> str | None:
    payload = row["payload"] or {}
    if row["event_type"] == EventType.PLEDGE.value:
        action = norm(payload.get("action"))
        if action not in p.pledge_actions:
            return None
        pct = num(payload.get("pct_of_capital"))
        if action == "creation" and pct is not None and pct < p.min_pct_of_capital:
            return None
        return action
    txn = norm(payload.get("txn_type"))
    if txn not in p.insider_pledge_txns:
        return None
    return "invocation" if txn == "pledge_invoke" else "creation"


class S6PledgeSebi:
    code = "S6"
    name = "Pledge creation/invocation and SEBI orders"

    def run(self, ctx: RunContext) -> list[SignalOutput]:
        p = ctx.params.s6
        pledges = ctx.events([EventType.PLEDGE], lookback_cal_days=0)
        insiders = ctx.events([EventType.INSIDER_TRADE], lookback_cal_days=0)
        orders = ctx.events([EventType.SEBI_ORDER], lookback_cal_days=0)

        frames = []
        if len(pledges):
            frames.append(dedupe(pledges.df, ("promoter_name", "action", "shares")))
        if len(insiders):
            it = insiders.df[insiders.df["payload"].map(
                lambda pl: norm((pl or {}).get("txn_type")) in p.insider_pledge_txns)]
            frames.append(dedupe(it, ("person_name", "txn_type", "quantity")))
        frames = [f for f in frames if not f.empty]
        rows = []
        if frames:
            pl = pd.concat(frames, ignore_index=True)
            pl = pl.assign(_kind=[_pledge_kind(r, p) for _, r in pl.iterrows()],
                           _family="pledge")
            rows.append(pl[pl["_kind"].notna()])
        if len(orders):
            od = orders.df[orders.df["key"].notna()]
            if p.sebi_order_types:
                od = od[od["payload"].map(
                    lambda x: norm((x or {}).get("order_type")) in p.sebi_order_types)]
            od = dedupe(od, ("title", "order_type"))
            if not od.empty:
                od = od.assign(_kind=[norm(x.get("order_type")) or "order" for x in od["payload"]],
                               _family="sebi_order")
                rows.append(od)
        rows = [r for r in rows if not r.empty]
        if not rows:
            return []
        allrows = pd.concat(rows, ignore_index=True).sort_values(["fpa", "event_id"],
                                                                 kind="mergesort")
        allrows = allrows.assign(_day=[t.date() for t in allrows["fpa"]])

        outputs: list[SignalOutput] = []
        for (key, _day, family), group in allrows.groupby(["key", "_day", "_family"], sort=False):
            as_of = group["fpa"].iloc[0]
            used = group[group["fpa"] <= as_of]
            kinds = list(dict.fromkeys(used["_kind"]))
            if family == "pledge":
                days = p.pledge_veto_days
                strength = (p.invocation_strength if "invocation" in kinds
                            else p.creation_strength)
                reason = f"promoter pledge {'/'.join(kinds)}"
                pct = [num(x.get("pct_of_capital")) for x in used["payload"]]
                pct = [v for v in pct if v is not None]
                if pct:
                    reason += f" ({max(pct):.2f}% of capital)"
            else:
                days = p.sebi_order_veto_days
                strength = p.sebi_order_strength
                title = str(used["payload"].iloc[0].get("title", ""))[:80]
                reason = f"SEBI {'/'.join(kinds)}: {title}"
            try:
                expires = close_of(ctx.shift_trading_day(as_of.date(), days))
            except ValueError:
                continue
            outputs.append(make_output(
                code=self.code, kind=SignalKind.VETO, as_of=as_of, reason=reason, key=key,
                ctx=ctx, used=used,
                strength=strength, expires_at=expires))
        return in_run(ctx, outputs)
