"""Registry of the India Tier 1 signals and the one function that runs them over a date range."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import date

import pandas as pd

from alphaprint.core.models import SignalOutput
from alphaprint.core.store import Store
from alphaprint.signals.base import PitViolation, RunContext, Signal, sort_outputs
from alphaprint.signals.params import SignalParams
from alphaprint.signals.s1_insider import S1InsiderComposite
from alphaprint.signals.s2_preferential import S2PreferentialAllotment
from alphaprint.signals.s3_surveillance import S3Surveillance
from alphaprint.signals.s4_anchor_unlock import S4AnchorUnlock
from alphaprint.signals.s5_ratings import S5Ratings
from alphaprint.signals.s6_pledge_sebi import S6PledgeSebi
from alphaprint.signals.s9_bulk_deals import S9BulkDeals

REGISTRY: dict[str, Callable[[], Signal]] = {
    "S1": S1InsiderComposite,
    "S2": S2PreferentialAllotment,
    "S3": S3Surveillance,
    "S4": S4AnchorUnlock,
    "S5": S5Ratings,
    "S6": S6PledgeSebi,
    "S9": S9BulkDeals,
}

# Signals run when no codes are given. S9 is off: its first event study found bulk-deal buys
# drift up afterwards (+1.3% abnormal at 20 days), so a don't-chase veto blocks good entries.
# It stays registered and runs when asked for by code.
DEFAULT_CODES: tuple[str, ...] = ("S1", "S2", "S3", "S4", "S5", "S6")


def build(codes: Sequence[str] | None = None) -> list[Signal]:
    codes = [c.strip().upper() for c in codes or DEFAULT_CODES if c.strip()]
    unknown = [c for c in codes if c not in REGISTRY]
    if unknown:
        raise KeyError(f"unknown signal codes {unknown}; known: {sorted(REGISTRY)}")
    return [REGISTRY[c]() for c in codes]


def run_signals(store: Store, start: date, end: date, codes: Sequence[str] | None = None,
                params: SignalParams | None = None) -> list[SignalOutput]:
    """Run the chosen signals (default: DEFAULT_CODES) for outputs with as_of in [start, end]."""
    ctx = RunContext.for_dates(store, start, end, params)
    outputs: list[SignalOutput] = []
    for signal in build(codes):
        produced = signal.run(ctx)
        for o in produced:
            if o.signal_code != signal.code:
                raise ValueError(f"{signal.code} emitted an output coded {o.signal_code}")
            if not ctx.start <= o.as_of <= ctx.end:
                raise PitViolation(f"{signal.code} emitted as_of {o.as_of} outside the run")
        outputs.extend(produced)
    return sort_outputs(outputs)


def monthly_counts(outputs: Sequence[SignalOutput]) -> pd.DataFrame:
    """Rows: month (YYYY-MM); columns: '<code> <kind>'; values: number of outputs."""
    if not outputs:
        return pd.DataFrame()
    df = pd.DataFrame({
        "month": [o.as_of.strftime("%Y-%m") for o in outputs],
        "signal": [f"{o.signal_code} {o.kind.value}" for o in outputs],
    })
    table = df.pivot_table(index="month", columns="signal", aggfunc="size", fill_value=0)
    table = table.reindex(sorted(table.columns), axis=1)
    table.loc["total"] = table.sum()
    table.columns.name = None
    return table.astype(int)
