"""Fixtures for the filings tests: recorded samples under tests/fixtures/engine/filings, a
resolver built from recorded reference data, and a fake fetcher that never touches the network.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from alphaprint.core import config
from alphaprint.core.http import FetchError, FetchResult
from alphaprint.engine.filings import common, pdfs, ratings, refdata
from alphaprint.engine.filings.common import LockedStore, ensure_tables

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "engine" / "filings"


def fx(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@pytest.fixture(autouse=True)
def _no_network_retry_wait(monkeypatch):
    """The retry after a network failure waits 30 s in real runs; tests don't wait."""
    monkeypatch.setattr(common, "NET_RETRY_WAIT", 0)


@pytest.fixture
def resolver() -> refdata.Resolver:
    bse = refdata.parse_bse_scrips(fx("bse_scrips.json"))
    nse = refdata.parse_nse_equity(fx("nse_equity.csv"))
    return refdata.Resolver.from_rows(bse, nse)


@pytest.fixture
def tmp_raw(tmp_path, monkeypatch) -> Path:
    """Point raw snapshots at a temp folder so tests never write under data/."""
    root = tmp_path / "raw"
    monkeypatch.setattr(config, "RAW_DIR", root)
    return root


@pytest.fixture
def lstore(store, tmp_raw) -> LockedStore:
    s = LockedStore(store)
    ensure_tables(s)
    refdata.ensure_tables(s)
    pdfs.ensure_tables(s)
    ratings.ensure_tables(s)
    return s


class FakeFetcher:
    """Serves recorded bytes by URL substring; records every request."""

    def __init__(self, routes: dict[str, bytes]):
        self.routes = routes
        self.calls: list[str] = []

    def _match(self, url: str) -> FetchResult:
        self.calls.append(url)
        for key, content in self.routes.items():
            if key in url:
                return FetchResult(url=url, status=200, content=content, headers={})
        raise FetchError(url, 404)

    def get(self, url, *, params=None, headers=None, referer=None) -> FetchResult:
        return self._match(url)

    def post(self, url, data, *, headers=None, referer=None) -> FetchResult:
        key = f"{url}?smid={data.get('smid')}&page={data.get('doDirect')}" \
            if isinstance(data, dict) else url
        return self._match(key)


class FlakyFetcher(FakeFetcher):
    """FakeFetcher whose URLs containing `fail_on` raise a network error (no HTTP status, as a
    timeout does) their first `fails` times."""

    def __init__(self, routes: dict[str, bytes], fail_on: str, fails: int):
        super().__init__(routes)
        self.fail_on, self.fails, self.failed = fail_on, fails, 0

    def get(self, url, *, params=None, headers=None, referer=None) -> FetchResult:
        if self.fail_on in url and self.failed < self.fails:
            self.failed += 1
            self.calls.append(url)
            raise FetchError(url, None, "timed out")
        return super().get(url, params=params, headers=headers, referer=referer)
