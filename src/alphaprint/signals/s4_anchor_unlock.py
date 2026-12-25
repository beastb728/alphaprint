"""S4 IPO anchor 30-day lock-in expiry (calendar veto).

The SEBI staff study of 242 mainboard IPOs (2022-25) found a -3.5% mean and about -6% median move
over days T+29 to T+33 when more than 10% of the anchor book exits at the 30-day unlock. How many
will exit is unknown in advance, so strength rises with the two proxies known at listing: a small
issue (under Rs250 crore) and a high FPI share of the anchor book.

Veto window: from the open of the trading day before `lockin_30_end` to the close of the
`days_after`-th trading day after it.
"""

from __future__ import annotations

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
    num,
)

ANCHOR_DEDUPE_FIELDS = ("listing_date", "lockin_30_end", "issue_size_cr")
WINDOW_OPEN_TIME = time(8, 30)


def fpi_share(payload: dict) -> float | None:
    """FPI share of the anchor book, by shares when every anchor has them, else by count."""
    anchors = [a for a in (payload or {}).get("anchor_investors") or [] if isinstance(a, dict)]
    if not anchors:
        return None
    fpi = [a for a in anchors if norm(a.get("category")) == "fpi"]
    shares = [num(a.get("shares")) for a in anchors]
    if all(s is not None for s in shares) and sum(shares) > 0:
        return sum(num(a.get("shares")) for a in fpi) / sum(shares)
    return len(fpi) / len(anchors)


class S4AnchorUnlock:
    code = "S4"
    name = "IPO anchor 30-day unlock"

    def run(self, ctx: RunContext) -> list[SignalOutput]:
        p = ctx.params.s4
        raw = ctx.events([EventType.IPO_ANCHOR], lookback_cal_days=p.warmup_cal_days)
        if not len(raw):
            return []
        anchors = dedupe(raw.df, ANCHOR_DEDUPE_FIELDS, with_date=False)
        outputs: list[SignalOutput] = []
        unlocks = [("lockin_30_end", 30)] + ([("lockin_90_end", 90)] if p.include_90 else [])
        for _, ev in anchors.iterrows():
            payload = ev["payload"]
            size = num(payload.get("issue_size_cr"))
            share = fpi_share(payload)
            small = size is not None and size < p.small_issue_cr
            strength = (p.base_strength + p.w_small_issue * float(small)
                        + p.w_fpi * min(1.0, (share or 0.0) / p.fpi_share_full))
            for field_, days in unlocks:
                unlock = as_date(payload.get(field_))
                if unlock is None:
                    continue
                try:
                    first_day = ctx.shift_trading_day(unlock, -p.days_before)
                    last_day = ctx.shift_trading_day(unlock, p.days_after)
                except ValueError:
                    continue
                as_of = max(at_ist(first_day, WINDOW_OPEN_TIME), ev["fpa"])
                expires = close_of(last_day)
                if as_of >= expires:
                    continue
                parts = [f"anchor {days}-day unlock on {unlock.isoformat()}"]
                if size is not None:
                    parts.append(f"issue Rs{size:,.0f}cr")
                if share is not None:
                    parts.append(f"FPI share of anchors {share:.0%}")
                outputs.append(make_output(
                    code=self.code, kind=SignalKind.VETO, as_of=as_of, reason="; ".join(parts),
                    key=ev["key"], ctx=ctx, used=ev, strength=strength,
                    expires_at=expires))
        return in_run(ctx, outputs)
