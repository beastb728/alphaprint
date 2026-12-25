"""Time helpers. Every timestamp in the system is timezone-aware; naive datetimes are rejected."""

from __future__ import annotations

from datetime import date, datetime, time

from alphaprint.core.config import IST


class NaiveDatetimeError(ValueError):
    """Raised when a timestamp without a timezone reaches the store or a signal."""


def now_ist() -> datetime:
    return datetime.now(IST)


def require_aware(ts: datetime, what: str = "timestamp") -> datetime:
    if ts.tzinfo is None or ts.tzinfo.utcoffset(ts) is None:
        raise NaiveDatetimeError(f"{what} must be timezone-aware, got naive {ts!r}")
    return ts


def to_ist(ts: datetime) -> datetime:
    return require_aware(ts).astimezone(IST)


def ist(year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0) -> datetime:
    """Build an IST timestamp: ist(2026, 1, 5, 21, 0) -> 2026-01-05 21:00 IST."""
    return datetime(year, month, day, hour, minute, second, tzinfo=IST)


def at_ist(d: date, t: time) -> datetime:
    """Combine a calendar date and a wall-clock time in IST."""
    return datetime.combine(d, t, tzinfo=IST)
