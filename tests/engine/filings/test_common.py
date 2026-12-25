from datetime import date, datetime

import pytest

from alphaprint.core.config import IST
from alphaprint.core.timeutil import ist
from alphaprint.engine.filings.common import (
    date_windows,
    month_windows,
    num,
    parse_iso_ist,
    parse_nse_date,
    parse_nse_dt,
    pit_from_date,
    window_status,
)


@pytest.mark.parametrize(("text", "expected"), [
    ("03-Jan-2020 22:38", ist(2020, 1, 3, 22, 38)),
    ("24-Dec-2026 23:34:27", ist(2026, 12, 24, 23, 34, 27)),
    ("03-Dec-2026, 17-37", ist(2026, 12, 3, 17, 37)),
    ("16-NOV-2026", ist(2026, 11, 16)),
    ("", None),
    ("-", None),
    ("2026-12-24", None),
])
def test_parse_nse_dt(text, expected):
    assert parse_nse_dt(text) == expected


def test_parse_nse_dt_is_aware_ist():
    dt = parse_nse_dt("03-Jan-2020 22:38")
    assert dt.tzinfo is IST
    assert parse_nse_date("14-Oct-2019") == date(2019, 10, 14)


def test_parse_iso_ist_treats_bse_wall_clock_as_ist():
    dt = parse_iso_ist("2020-01-02T23:52:32.047")
    assert dt == datetime(2020, 1, 2, 23, 52, 32, 47000, tzinfo=IST)
    assert parse_iso_ist(None) is None
    assert parse_iso_ist("garbage") is None


@pytest.mark.parametrize(("value", "expected"), [
    ("1,23,456", 123456.0), ("51258", 51258.0), ("     0.00", 0.0), ("-", None), ("NA", None),
    (None, None), ("Nil", None), (12, 12.0), (".27", 0.27), ("Rs. 1,000", 1000.0),
])
def test_num(value, expected):
    assert num(value) == expected


def test_pit_from_date_live_fetch_is_exact():
    fetched = ist(2026, 12, 24, 18, 0)
    at, estimated = pit_from_date(date(2026, 12, 24), fetched)
    assert at == fetched and not estimated


def test_pit_from_date_backfill_uses_end_of_day_estimate():
    at, estimated = pit_from_date(date(2026, 12, 20), ist(2026, 12, 25, 11, 0))
    assert at == ist(2026, 12, 20, 23, 59, 59) and estimated


def test_windows_cover_range_without_gaps():
    ws = list(date_windows(date(2020, 1, 1), date(2020, 1, 20), 7))
    assert ws[0] == (date(2020, 1, 1), date(2020, 1, 7))
    assert ws[-1] == (date(2020, 1, 15), date(2020, 1, 20))
    ms = list(month_windows(date(2020, 1, 15), date(2020, 3, 10)))
    assert ms == [(date(2020, 1, 15), date(2020, 1, 31)), (date(2020, 2, 1), date(2020, 2, 29)),
                  (date(2020, 3, 1), date(2020, 3, 10))]


def test_recent_windows_stay_partial():
    assert window_status(date(2020, 1, 31)) == "done"
    assert window_status(date.today()) == "partial"
