"""S9 bulk-deal buys: "don't chase" veto for trading days +1 to +5 after the deal.

Rajvanshi (81,506 NSE bulk deals, 2010-19): buy-only deals earn +6.3% over days -7 to 0, +0.71%
on day +1, then reverse by about -0.84% over days +2 to +5. A follower who sees the deal at 21:00
cannot capture the run-up, so the deal blocks new entries until the close of day +5.

Buyer identity is untested; `buyer_filter` is the hook. By default every buyer counts; the
params' include/exclude regexes, or a custom callable, narrow it later.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import time

from alphaprint.core.models import EventType, SignalKind, SignalOutput
from alphaprint.core.timeutil import at_ist
from alphaprint.signals.base import (
    RunContext,
    as_date,
    close_of,
    dedupe,
    in_run,
    make_output,
    norm,
)

BuyerFilter = Callable[[str, dict], bool]
DEAL_DEDUPE_FIELDS = ("client_name", "side", "quantity", "price")
VETO_OPEN = time(8, 30)


def pattern_filter(include: tuple[str, ...], exclude: tuple[str, ...]) -> BuyerFilter:
    inc = [re.compile(x, re.IGNORECASE) for x in include]
    exc = [re.compile(x, re.IGNORECASE) for x in exclude]

    def accept(client_name: str, payload: dict) -> bool:
        if inc and not any(r.search(client_name) for r in inc):
            return False
        return not any(r.search(client_name) for r in exc)

    return accept


class S9BulkDeals:
    code = "S9"
    name = "Bulk-deal buy: don't chase"

    def __init__(self, buyer_filter: BuyerFilter | None = None):
        self.buyer_filter = buyer_filter

    def run(self, ctx: RunContext) -> list[SignalOutput]:
        p = ctx.params.s9
        types = [EventType.BULK_DEAL] + ([EventType.BLOCK_DEAL] if p.include_block_deals else [])
        raw = ctx.events(types, lookback_cal_days=0)
        if not len(raw):
            return []
        accept = self.buyer_filter or pattern_filter(p.buyer_include_patterns,
                                                     p.buyer_exclude_patterns)
        deals = dedupe(raw.df, DEAL_DEDUPE_FIELDS)
        deals = deals.assign(
            _day=[as_date(d) for d in deals["event_date"]],
            _side=[norm(pl.get("side")) for pl in deals["payload"]],
            _client=[norm(pl.get("client_name")) for pl in deals["payload"]],
        )
        sold = deals[deals["_side"] == "sell"]
        sells = set(zip(sold["key"], sold["_day"], sold["_client"], strict=True))
        buys = deals[deals["_side"] == "buy"]
        if p.require_buy_only and not buys.empty:
            churn = [(k, d, c) in sells for k, d, c in
                     zip(buys["key"], buys["_day"], buys["_client"], strict=True)]
            buys = buys[[not x for x in churn]]
        if not buys.empty:
            keep = [accept(str(pl.get("client_name", "")), pl) for pl in buys["payload"]]
            buys = buys[keep]
        if buys.empty:
            return []

        groups: dict[tuple, list] = {}
        cols = ["key", "day", "fpa", "event_id", "event_ids", "payload"]
        for rec in buys.rename(columns={"_day": "day"})[cols].itertuples(index=False):
            groups.setdefault((rec.key, rec.day), []).append(rec)

        outputs: list[SignalOutput] = []
        for (key, day), recs in groups.items():
            first_public = recs[0].fpa
            used = [r for r in recs if r.fpa <= first_public]
            try:
                expires = close_of(ctx.shift_trading_day(day, p.last_day))
                as_of = first_public if p.first_day <= 1 else max(
                    first_public, at_ist(ctx.shift_trading_day(day, p.first_day), VETO_OPEN))
            except ValueError:
                continue
            if as_of >= expires:
                continue
            clients = sorted({str(r.payload.get("client_name", "")).strip() for r in used})
            reason = (f"bulk buy on {day.isoformat()} by {', '.join(clients)[:120]}; "
                      f"no new entry on days +{p.first_day} to +{p.last_day}")
            outputs.append(make_output(
                code=self.code, kind=SignalKind.VETO, as_of=as_of, reason=reason, key=key,
                ctx=ctx, used=used, strength=1.0, expires_at=expires))
        return in_run(ctx, outputs)

