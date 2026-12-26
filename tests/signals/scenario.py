"""A small store with one event of every kind the signals use, in March 2024, plus copies of
some of them that only become public after the month (to prove they are never used)."""

from __future__ import annotations

from datetime import date

from alphaprint.core.models import EventType
from alphaprint.core.timeutil import ist
from tests.signals.helpers import (
    ISIN2,
    SYM2,
    add_mcap,
    add_prices,
    insider_buy,
    make_event,
    path,
    pledge,
    zigzag,
)

START, END = date(2024, 3, 1), date(2024, 3, 31)


def in_month_events():
    return [
        insider_buy(ist(2024, 3, 22, 19, 0)),
        make_event(EventType.PREFERENTIAL_ALLOTMENT, {
            "stage": "board_approval", "shares": 1_000_000, "price": 99.0,
            "allottees": [{"name": "P", "category": "promoter"}]},
            ist(2024, 3, 21, 19, 0), isin=ISIN2, symbol=SYM2),
        make_event(EventType.SURVEILLANCE_CHANGE, {
            "list_name": "asm_st", "action": "entry", "effective_date": "2024-03-05"},
            ist(2024, 3, 4, 19, 0), isin=ISIN2, symbol=SYM2),
        make_event(EventType.IPO_ANCHOR, {
            "issue_size_cr": 150, "listing_date": "2024-02-14", "lockin_30_end": "2024-03-15",
            "lockin_90_end": "2024-05-14",
            "anchor_investors": [{"name": "F", "category": "fpi", "shares": 10}]},
            ist(2024, 2, 12, 20, 0), isin="INE444E01055", symbol="NEWIPO"),
        make_event(EventType.RATING_ACTION, {
            "agency": "care", "action": "downgrade", "new_rating": "CARE D",
            "old_rating": "CARE BB"}, ist(2024, 3, 6, 18, 0), isin="INE555F01066",
            symbol="DEFCO"),
        pledge(ist(2024, 3, 7, 18, 0), isin="INE555F01066", symbol="DEFCO"),
        make_event(EventType.SEBI_ORDER, {"title": "Interim order", "order_type": "interim"},
                   ist(2024, 3, 8, 18, 0), isin="INE555F01066", symbol="DEFCO"),
        make_event(EventType.BULK_DEAL, {
            "client_name": "Alpha", "side": "buy", "quantity": 1, "price": 1.0},
            ist(2024, 3, 11, 21, 0), isin=ISIN2, symbol=SYM2),
    ]


def late_events():
    """Facts dated inside March but first public in April: must never appear in March runs."""
    april = ist(2024, 4, 2, 10, 0)
    return [
        pledge(april, event_date=date(2024, 3, 1)),  # would block the S1 buy if visible
        make_event(EventType.SURVEILLANCE_CHANGE, {
            "list_name": "asm_st", "action": "exit", "effective_date": "2024-03-08"},
            april, isin=ISIN2, symbol=SYM2, event_date=date(2024, 3, 7)),
        make_event(EventType.RATING_ACTION, {
            "agency": "icra", "action": "default", "new_rating": "[ICRA]D",
            "old_rating": "[ICRA]BB"}, april, event_date=date(2024, 3, 20)),
        make_event(EventType.BULK_DEAL, {
            "client_name": "Late", "side": "buy", "quantity": 1, "price": 1.0},
            april, event_date=date(2024, 3, 28)),
        insider_buy(april, event_date=date(2024, 3, 25), person="Late Buyer"),
    ]


def build(store, with_late: bool = False) -> None:
    add_prices(store, path((250, 100, 100), (70, 100, 80)), volume=200_000)
    add_mcap(store, shares=100_000_000)  # about Rs800-1,000 crore: inside S1's band
    add_prices(store, zigzag(320, 100, 0.01), isin=ISIN2, symbol=SYM2)
    store.upsert_events(in_month_events())
    if with_late:
        store.upsert_events(late_events())
