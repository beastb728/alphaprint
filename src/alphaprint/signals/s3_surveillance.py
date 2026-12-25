"""S3 surveillance entries: short-term ASM, long-term ASM and GSM (veto and exit).

An entry (or a move to a stricter stage) vetoes the stock from the moment it is announced.
Moves to a lighter stage and changes flagged `source_switch` are ignored (see S3Params). Because a veto
cannot be withdrawn later without looking ahead, it is issued in short slices: the first at the
announcement, then a renewal every `refresh_days` trading days while no exit is public and in
effect, up to `max_days` per list. The veto therefore lapses within `refresh_days` of an exit.

Optional (off by default): a GSM exit emits a weak long when the stock is on no other list.
"""

from __future__ import annotations

from datetime import date, datetime, time

import pandas as pd

from alphaprint.core.models import EventType, SignalKind, SignalOutput
from alphaprint.core.timeutil import at_ist
from alphaprint.signals.base import (
    PitEvents,
    RunContext,
    as_date,
    close_of,
    dedupe,
    in_run,
    make_output,
    norm,
)
from alphaprint.signals.features import liquidity, trailing_return

SURV_DEDUPE_FIELDS = ("list_name", "action", "effective_date", "stage")
STARTS = ("entry", "stage_change")
RENEWAL_TIME = time(8, 30)  # before the 09:15 open, so a renewal acts on that day's open


def _list(row: pd.Series) -> str:
    return norm(row["payload"].get("list_name"))


def _action(row: pd.Series) -> str:
    return norm(row["payload"].get("action"))


class S3Surveillance:
    code = "S3"
    name = "Surveillance entry veto"

    def run(self, ctx: RunContext) -> list[SignalOutput]:
        p = ctx.params.s3
        longest = max([p.max_days.get(lst, 60) for lst in p.lists] or [60])
        warmup = int(longest * 1.6) + 15
        raw = ctx.events([EventType.SURVEILLANCE_CHANGE], lookback_cal_days=warmup)
        if not len(raw):
            return []
        events = PitEvents(dedupe(raw.df, SURV_DEDUPE_FIELDS, with_date=False), ctx.resolver)
        df = events.df.assign(_list=[norm(pl.get("list_name")) for pl in events.df["payload"]],
                              _action=[norm(pl.get("action")) for pl in events.df["payload"]])
        df = df[df["_list"].isin(set(p.lists))]
        keep = pd.Series(True, index=df.index)
        if p.skip_source_switch:
            keep &= pd.Series([not pl.get("source_switch") for pl in df["payload"]], index=df.index)
        if not p.stage_down_starts:
            keep &= pd.Series(
                [not (a == "stage_change" and norm(pl.get("stage_direction")) == "down")
                 for a, pl in zip(df["_action"], df["payload"], strict=True)], index=df.index)
        df = df[keep]
        if df.empty:
            return []

        outputs: list[SignalOutput] = []
        for (key, lst), seq in df.groupby(["key", "_list"], sort=True):
            starts = seq[seq["_action"].isin(STARTS)]
            exits = seq[seq["_action"] == "exit"]
            start_rows = list(starts.iterrows())
            for i, (_, ev) in enumerate(start_rows):
                nxt = start_rows[i + 1][1]["fpa"] if i + 1 < len(start_rows) else None
                outputs.extend(self._chain(ctx, key, lst, ev, exits, nxt))
            if p.gsm_exit_long and lst == "gsm":
                outputs.extend(self._gsm_exit_longs(ctx, key, exits, events))
        return in_run(ctx, outputs)

    def _chain(self, ctx: RunContext, key: str, lst: str, ev: pd.Series, exits: pd.DataFrame,
               superseded_at: datetime | None) -> list[SignalOutput]:
        p = ctx.params.s3
        t0: datetime = ev["fpa"]
        eff = as_date(ev["payload"].get("effective_date"))
        anchor: date = max(t0.date(), eff) if eff else t0.date()
        max_days = p.max_days.get(lst, 60)
        try:
            last_day = ctx.shift_trading_day(anchor, max_days)
        except ValueError:
            return []

        runup = trailing_return(ctx.bars(key, t0), p.runup_sessions)
        strength = 1.0 if runup is not None and runup >= p.strong_runup else p.base_strength
        stage = ev["payload"].get("stage")
        what = f"{lst} {_action(ev)}" + (f" (stage {stage})" if stage else "")
        if runup is not None:
            what += f"; {p.runup_sessions}-session run-up {runup:+.1%}"
        used = ev

        out: list[SignalOutput] = []
        prev_expires: datetime | None = None
        k = 0
        while True:
            if k == 0:
                as_of = t0
            else:
                try:
                    as_of = at_ist(ctx.shift_trading_day(t0.date(), k * p.refresh_days),
                                   RENEWAL_TIME)
                except ValueError:
                    break
                if as_of.date() > last_day:
                    break
                if superseded_at is not None and superseded_at <= as_of:
                    break
                if self._exited(exits, t0, as_of):
                    break
            try:
                slice_end = ctx.shift_trading_day(t0.date(), (k + 1) * p.refresh_days)
            except ValueError:
                slice_end = last_day
            expires = close_of(min(slice_end, last_day))
            if expires <= as_of or (prev_expires is not None and expires <= prev_expires):
                break
            prev_expires = expires
            reason = what if k == 0 else f"{what}; renewal {k}, no exit public"
            out.append(make_output(code=self.code, kind=SignalKind.VETO, as_of=as_of,
                                   reason=reason, key=key, ctx=ctx, used=used,
                                   strength=strength, expires_at=expires))
            if as_of > ctx.end:
                break
            k += 1
        return out

    @staticmethod
    def _exited(exits: pd.DataFrame, t0: datetime, as_of: datetime) -> bool:
        """An exit announced after the entry, public by as_of and in effect by as_of's date."""
        for _, ex in exits.iterrows():
            if t0 < ex["fpa"] <= as_of:
                eff = as_date(ex["payload"].get("effective_date"))
                if eff is None or as_of.date() >= eff:
                    return True
        return False

    def _gsm_exit_longs(self, ctx: RunContext, key: str, exits: pd.DataFrame,
                        events: PitEvents) -> list[SignalOutput]:
        p = ctx.params.s3
        out = []
        for _, ex in exits.iterrows():
            as_of = ex["fpa"]
            seen = events.visible(as_of, key=key)
            latest: dict[str, str] = {}
            for _, row in seen.iterrows():
                latest[_list(row)] = _action(row)
            still_listed = any(a in STARTS for lst, a in latest.items() if lst != "gsm")
            if still_listed:
                continue
            if not liquidity(ctx, ctx.bars(key, as_of), ctx.params.liquidity, as_of).ok:
                continue
            out.append(make_output(code=self.code, kind=SignalKind.LONG_ENTRY, as_of=as_of,
                                   reason="gsm exit (weak long, experimental)", key=key,
                                   ctx=ctx, used=ex, strength=p.gsm_exit_strength,
                                   hold_days=p.gsm_exit_hold_days))
        return out
