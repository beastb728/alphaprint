"""Shared fixtures (owned by the coordinator). Unit tests never touch the network or the real
store: use the `store` fixture, which is a fresh DuckDB file in a temp folder."""

from __future__ import annotations

import os

import pytest

from alphaprint.core.store import Store


@pytest.fixture(autouse=True)
def _isolated_locks(tmp_path, monkeypatch):
    """Pacing lock files go to a temp folder, never the real data/locks."""
    from alphaprint.core import config

    monkeypatch.setattr(config, "LOCK_DIR", tmp_path / "locks")


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "test.duckdb")
    yield s
    s.close()


@pytest.fixture
def raw_root(tmp_path):
    return tmp_path / "raw"


def pytest_collection_modifyitems(config, items):
    if os.environ.get("ALPHAPRINT_NETWORK_TESTS") == "1":
        return
    skip = pytest.mark.skip(reason="network test; set ALPHAPRINT_NETWORK_TESTS=1 to run")
    for item in items:
        if "network" in item.keywords:
            item.add_marker(skip)
