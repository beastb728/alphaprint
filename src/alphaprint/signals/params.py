"""Every tunable number the India Tier 1 signals use, in one place.

Defaults come from `reports/India smart money leading signals.md`; the evidence behind each one is
written up in `docs/workstreams/signals.md`. Durations are in trading days unless the name ends in
`_cal_days`. Money is in rupees (`_inr`) or crore (`_cr`).

Override any value from JSON with `SignalParams.from_dict({"s1": {"hold_days": 30}})` or the CLI's
`--params file.json`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, fields, replace
from typing import Any

LAKH = 100_000
CRORE = 10_000_000


@dataclass(frozen=True)
class PriceParams:
    """How prices are read for every signal."""

    # A daily bar counts as public from this IST hour on its trade date (bhavcopy is out by about
    # 18:00). Before that, only the previous day's bar is known.
    bar_public_hour: int = 18
    # NSE equity series kept when a symbol has several rows on one day (others are bonds, etc.).
    nse_equity_series: tuple[str, ...] = ("EQ", "BE", "BZ", "SM", "ST", "SZ")
    # Exchanges tried in order when looking for a stock's bars.
    exchanges: tuple[str, ...] = ("NSE", "BSE")
    # Calendar days of history loaded before the run start for lookback windows.
    history_cal_days: int = 450


@dataclass(frozen=True)
class LiquidityParams:
    """Shared liquidity floor for long entries (S1, S2)."""

    adv_window: int = 60  # sessions for median daily traded value
    min_adv_inr: float = 25 * LAKH  # median daily traded value floor
    min_traded_fraction: float = 0.8  # share of sessions in the window with a trade
    min_price_inr: float = 10.0  # unadjusted last close; screens out penny stocks


@dataclass(frozen=True)
class S1Params:
    """Insider open-market buys in small, tradeable companies (see reports/Which insider buys
    work.md: chosen on 2020-23, held on 2024-26)."""

    # Every insider category: directors, KMP and designated persons carried more edge than
    # promoters, so none is left out.
    categories: tuple[str, ...] = ("promoter", "promoter_group", "director", "kmp",
                                   "designated_person", "immediate_relative", "other")
    min_value_inr: float = 0.0  # summed qualifying buys that day; a size floor added nothing
    # Skip buys after a steep fall: the old "after a fall" gate picked the losing half.
    lookback_sessions: int = 63
    min_prior_return: float | None = -0.30
    require_price_history: bool = True
    # Company size band, from mkt_market_cap (shares x last close).
    min_market_cap_cr: float | None = 500.0
    max_market_cap_cr: float | None = 2_000.0
    require_market_cap: bool = True  # unknown size -> skip
    estimate_market_cap: bool = False  # fall back to shares inferred from insider filings
    min_median_value_inr: float = 1 * CRORE  # on top of the shared liquidity floor
    # Guard: no pledge creation (or insider pledge) visible in this window before the signal.
    pledge_lookback_cal_days: int = 90
    # Sell veto (reports/Insider selling as an exit signal.md): skip when a promoter or the
    # promoter group sold in the window up to the buy, or any insider sold the same disclosure
    # day. Open-market sells only; ESOP-related sells (seller got ESOP shares in the prior
    # esop_lookback_cal_days) do not count.
    sell_veto: bool = True
    sell_veto_promoter_days: int = 30
    sell_veto_same_day: bool = True
    esop_lookback_cal_days: int = 365
    # Output.
    hold_days: int = 60
    rearm_cal_days: int = 30  # at most one S1 entry per stock in this window
    warmup_cal_days: int = 120  # history scanned before the run start to apply rearm
    # Strength: directors/KMP/designated persons ranked above promoter-only buys.
    base_strength: float = 0.7
    w_non_promoter: float = 0.3


@dataclass(frozen=True)
class S2Params:
    """Promoter preferential allotments in small, low-volatility stocks."""

    stages: tuple[str, ...] = ("board_approval", "egm_notice")
    max_market_cap_cr: float = 5_000.0  # "small": used when market cap is known or estimated
    max_adv_inr: float = 5 * CRORE  # size proxy when market cap is unknown
    vol_window: int = 60
    max_daily_vol: float = 0.03  # stdev of daily returns; stands in for "below-median vol"
    require_price_history: bool = True
    dedupe_cal_days: int = 120  # a later stage of the same allotment does not re-trigger
    apply_pledge_guard: bool = True
    pledge_lookback_cal_days: int = 90
    hold_days: int = 15
    base_strength: float = 0.5
    w_owner_manager: float = 0.2  # promoters take at least half the allotment
    w_low_vol: float = 0.15
    w_small: float = 0.15
    warrant_penalty: float = 0.1  # warrants need only 25% paid up front


@dataclass(frozen=True)
class S3Params:
    """Surveillance entries (ASM short-term, ASM long-term, GSM)."""

    lists: tuple[str, ...] = ("asm_st", "asm_lt", "gsm")
    # Longest veto per list if no exit is seen.
    max_days: dict[str, int] = field(
        default_factory=lambda: {"asm_st": 20, "asm_lt": 60, "gsm": 120, "esm": 60}
    )
    # The veto is re-issued every refresh_days while no exit is public, so it lapses within this
    # many trading days of an exit without using any future information.
    refresh_days: int = 5
    runup_sessions: int = 5
    strong_runup: float = 0.15  # a run-up at least this large before entry -> full strength
    base_strength: float = 0.7
    # A move to a lighter stage (payload stage_direction == "down", e.g. LT-ASM IV -> I) keeps
    # the stock listed but is not fresh bad news: it neither starts a new veto nor ends one.
    stage_down_starts: bool = False
    # Changes flagged source_switch are artefacts of NSE's Jan 2024 switch from circulars to the
    # daily REG_IND file, not real list moves.
    skip_source_switch: bool = True
    # GSM exit as a weak long, off by default.
    gsm_exit_long: bool = False
    gsm_exit_strength: float = 0.2
    gsm_exit_hold_days: int = 20


@dataclass(frozen=True)
class S4Params:
    """IPO anchor 30-day lock-in expiry."""

    days_before: int = 1  # veto starts this many trading days before lockin_30_end
    days_after: int = 4  # and ends at the close this many trading days after it
    include_90: bool = False  # the 90-day unlock showed a near-zero effect
    small_issue_cr: float = 250.0
    fpi_share_full: float = 0.5  # an FPI share of anchors at or above this earns the full bonus
    base_strength: float = 0.5
    w_small_issue: float = 0.25
    w_fpi: float = 0.25
    warmup_cal_days: int = 150


@dataclass(frozen=True)
class S5Params:
    """Rating default, issuer not cooperating, multi-notch downgrade."""

    actions: tuple[str, ...] = ("default", "issuer_not_cooperating")
    min_downgrade_notches: int = 2
    veto_below_investment_grade: bool = False  # one-notch cut into BB+ or lower
    veto_days: int = 60
    emit_exit: bool = True
    default_strength: float = 1.0
    not_cooperating_strength: float = 0.8
    notch_strength_base: float = 0.6  # n-notch cut: min(1, base + step * n)
    notch_strength_step: float = 0.1
    junk_strength: float = 0.6


@dataclass(frozen=True)
class S6Params:
    """Pledge creation or invocation, and appearance in a SEBI order."""

    pledge_actions: tuple[str, ...] = ("creation", "invocation")
    insider_pledge_txns: tuple[str, ...] = ("pledge", "pledge_invoke")
    min_pct_of_capital: float = 0.0  # ignore creations smaller than this, when the pct is given
    pledge_veto_days: int = 60
    creation_strength: float = 0.6
    invocation_strength: float = 1.0
    sebi_order_veto_days: int = 120
    sebi_order_strength: float = 1.0
    sebi_order_types: tuple[str, ...] = ()  # empty = every order type


@dataclass(frozen=True)
class S9Params:
    """Bulk-deal buys: don't chase on days +1 to +5."""

    first_day: int = 1
    last_day: int = 5
    require_buy_only: bool = True  # skip a client who also sold the stock the same day
    include_block_deals: bool = False
    buyer_include_patterns: tuple[str, ...] = ()  # regexes; empty = every buyer
    buyer_exclude_patterns: tuple[str, ...] = ()


@dataclass(frozen=True)
class SignalParams:
    prices: PriceParams = field(default_factory=PriceParams)
    liquidity: LiquidityParams = field(default_factory=LiquidityParams)
    s1: S1Params = field(default_factory=S1Params)
    s2: S2Params = field(default_factory=S2Params)
    s3: S3Params = field(default_factory=S3Params)
    s4: S4Params = field(default_factory=S4Params)
    s5: S5Params = field(default_factory=S5Params)
    s6: S6Params = field(default_factory=S6Params)
    s9: S9Params = field(default_factory=S9Params)

    def __post_init__(self) -> None:
        if not 20 <= self.s1.hold_days <= 60:
            raise ValueError(f"s1.hold_days must be 20-60, got {self.s1.hold_days}")
        if not 10 <= self.s2.hold_days <= 20:
            raise ValueError(f"s2.hold_days must be 10-20, got {self.s2.hold_days}")
        if self.s9.first_day < 1 or self.s9.last_day < self.s9.first_day:
            raise ValueError("s9 needs 1 <= first_day <= last_day")
        if self.s3.refresh_days < 1:
            raise ValueError("s3.refresh_days must be at least 1")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, overrides: dict[str, Any] | None) -> SignalParams:
        """Defaults with the given sections and keys replaced. Unknown keys raise."""
        base = cls()
        if not overrides:
            return base
        changes: dict[str, Any] = {}
        for section, values in overrides.items():
            if section not in {f.name for f in fields(cls)}:
                raise KeyError(f"unknown params section {section!r}")
            current = getattr(base, section)
            known = {f.name: f for f in fields(current)}
            unknown = set(values) - set(known)
            if unknown:
                raise KeyError(f"unknown keys in params.{section}: {sorted(unknown)}")
            coerced = {}
            for key, value in values.items():
                default = getattr(current, key)
                coerced[key] = tuple(value) if isinstance(default, tuple) else value
            changes[section] = replace(current, **coerced)
        return replace(base, **changes)
