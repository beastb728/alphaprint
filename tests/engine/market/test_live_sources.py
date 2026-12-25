"""Live checks of the URL patterns (skipped unless ALPHAPRINT_NETWORK_TESTS=1). Each fetches one
small file through the polite Fetcher and runs the matching parser on it."""

from datetime import date

import pytest

from alphaprint.core.http import Fetcher
from alphaprint.engine.market import deals, prices, surveillance
from alphaprint.engine.market.common import unzip_first

pytestmark = pytest.mark.network


@pytest.fixture(scope="module")
def fetcher():
    return Fetcher()


def test_old_and_udiff_bhavcopy(fetcher):
    old = prices.parse_bhavcopy(date(2024, 7, 5), unzip_first(
        fetcher.get(prices.bhavcopy_url(date(2024, 7, 5))).content))
    new = prices.parse_bhavcopy(date(2024, 7, 8), unzip_first(
        fetcher.get(prices.bhavcopy_url(date(2024, 7, 8))).content))
    assert len(old) > 2000 and len(new) > 2000


def test_delivery_file(fetcher):
    df = prices.parse_delivery(fetcher.get(prices.delivery_url(date(2020, 1, 2))).content)
    assert df.delivery_qty.notna().sum() > 1000


def test_deal_history_csv(fetcher):
    raw = fetcher.get(deals.history_url("block", date(2025, 1, 1), date(2025, 1, 31))).content
    assert len(deals.parse_deals_csv(raw)) > 10


def test_reg_ind(fetcher):
    lists = surveillance.parse_reg_ind(
        fetcher.get(surveillance.reg_ind_url(date(2024, 4, 1))).content)
    assert len(lists["esm"]) > 10
