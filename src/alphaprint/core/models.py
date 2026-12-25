"""Shared data contracts between the data engine, signals, backtest and crypto workstreams.

Changing anything here changes the contract for every workstream: ask the coordinator first.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Protocol

from alphaprint.core.timeutil import require_aware


class EventType(StrEnum):
    BULK_DEAL = "bulk_deal"
    BLOCK_DEAL = "block_deal"
    INSIDER_TRADE = "insider_trade"  # SEBI PIT Reg 7 disclosures
    SAST_DISCLOSURE = "sast_disclosure"  # SEBI SAST Reg 29 stake changes
    PLEDGE = "pledge"  # SEBI SAST Reg 31 encumbrance events
    PREFERENTIAL_ALLOTMENT = "preferential_allotment"
    ANNOUNCEMENT = "announcement"  # any exchange announcement not covered by a finer type
    SURVEILLANCE_CHANGE = "surveillance_change"  # ASM / GSM / ESM entry, exit, stage change
    RATING_ACTION = "rating_action"
    AUDITOR_RESIGNATION = "auditor_resignation"
    SEBI_ORDER = "sebi_order"
    IPO_ANCHOR = "ipo_anchor"  # anchor book with lock-in end dates
    CORPORATE_ACTION = "corporate_action"
    # Crypto token unlock. symbol = token ticker (e.g. "ARB"); first_public_at = when the
    # schedule entry became public (known_since); a later revision sets superseded_on.
    TOKEN_UNLOCK = "token_unlock"


# Minimum payload keys each event type must carry. Collectors may add more keys freely.
REQUIRED_PAYLOAD_KEYS: dict[EventType, tuple[str, ...]] = {
    EventType.BULK_DEAL: ("client_name", "side", "quantity", "price"),
    EventType.BLOCK_DEAL: ("client_name", "side", "quantity", "price"),
    EventType.INSIDER_TRADE: (
        "person_name",
        "person_category",
        "txn_type",
        "mode",
        "quantity",
        "value_inr",
    ),
    EventType.SAST_DISCLOSURE: ("acquirer_name", "txn_type", "pre_pct", "post_pct"),
    EventType.PLEDGE: ("promoter_name", "action", "shares"),
    EventType.PREFERENTIAL_ALLOTMENT: ("stage", "allottees", "shares", "price"),
    EventType.ANNOUNCEMENT: ("category", "subject"),
    EventType.SURVEILLANCE_CHANGE: ("list_name", "action", "effective_date"),
    EventType.RATING_ACTION: ("agency", "action", "new_rating"),
    EventType.AUDITOR_RESIGNATION: ("auditor_name",),
    EventType.SEBI_ORDER: ("title", "order_type"),
    EventType.IPO_ANCHOR: (
        "issue_size_cr",
        "anchor_investors",
        "listing_date",
        "lockin_30_end",
        "lockin_90_end",
    ),
    EventType.CORPORATE_ACTION: ("action_type", "ex_date"),
    EventType.TOKEN_UNLOCK: ("token", "category", "amount", "pct_supply", "superseded_on"),
}


class AssetClass(StrEnum):
    IN_EQUITY = "in_equity"  # Indian cash equities (NSE/BSE)
    CRYPTO = "crypto"


def make_event_id(source: str, event_type: str, natural_key: str) -> str:
    """Deterministic id: the same filing collected twice gets the same id."""
    raw = f"{source}|{event_type}|{natural_key}".encode()
    return hashlib.sha1(raw).hexdigest()[:20]


@dataclass(slots=True)
class Event:
    """One public fact, stamped with the moment it first became public.

    first_public_at is the point-in-time key: backtests and signals may only use an event
    at or after this moment. Use the exchange's dissemination time when the source gives
    one; otherwise the time we first fetched it. For backfilled history without a
    dissemination time, estimate conservatively and set pit_estimated=True.
    """

    source: str
    event_type: EventType
    natural_key: str
    event_date: date
    first_public_at: datetime
    fetched_at: datetime
    payload: dict[str, Any]
    isin: str | None = None
    symbol: str | None = None
    exchange: str | None = None
    source_url: str | None = None
    pit_estimated: bool = False
    event_id: str = field(init=False)

    def __post_init__(self) -> None:
        self.event_type = EventType(self.event_type)
        require_aware(self.first_public_at, "first_public_at")
        require_aware(self.fetched_at, "fetched_at")
        missing = [k for k in REQUIRED_PAYLOAD_KEYS[self.event_type] if k not in self.payload]
        if missing:
            raise ValueError(f"{self.event_type} payload missing keys: {missing}")
        # SEBI orders can name entities without a listed security; everything else needs one.
        if not (self.isin or self.symbol) and self.event_type is not EventType.SEBI_ORDER:
            raise ValueError(f"{self.event_type} event needs an isin or symbol")
        self.event_id = make_event_id(self.source, self.event_type.value, self.natural_key)


class SignalKind(StrEnum):
    LONG_ENTRY = "long_entry"  # open or add a long position
    EXIT = "exit"  # close an existing position
    VETO = "veto"  # block new entries (and exit existing ones) until expires_at
    THROTTLE = "throttle"  # scale gross exposure; strength in [0, 1] is the allowed fraction


@dataclass(slots=True)
class SignalOutput:
    """What every signal emits. The backtest and the paper ledger consume only this."""

    signal_code: str  # "S1".."S16" as in the requirements doc
    kind: SignalKind
    as_of: datetime  # when the signal could first be acted on (>= triggering first_public_at)
    reason: str
    isin: str | None = None  # None for market-wide signals such as a crypto throttle
    symbol: str | None = None
    strength: float = 1.0
    hold_days: int | None = None  # trading days for LONG_ENTRY
    expires_at: datetime | None = None  # for VETO and THROTTLE
    event_ids: list[str] = field(default_factory=list)
    # Which book the signal applies to. A veto or throttle with no isin/symbol applies to
    # every holding of its own asset class only.
    asset_class: AssetClass = AssetClass.IN_EQUITY

    def __post_init__(self) -> None:
        self.kind = SignalKind(self.kind)
        self.asset_class = AssetClass(self.asset_class)
        require_aware(self.as_of, "as_of")
        if self.expires_at is not None:
            require_aware(self.expires_at, "expires_at")


class CostModel(Protocol):
    """Trading costs for one fill, in the account currency (INR for Indian equities)."""

    def fill_cost(self, side: str, quantity: float, price: float, trade_date: date) -> float: ...


class TaxModel(Protocol):
    """Tax owed on a list of realised trades (each with pnl, holding period) for one tax year."""

    def tax_due(self, realised: list[dict[str, Any]]) -> float: ...
