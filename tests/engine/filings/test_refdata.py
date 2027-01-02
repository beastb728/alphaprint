from alphaprint.engine.filings import refdata
from tests.engine.filings.conftest import fx


def test_parse_bse_scrips():
    rows = refdata.parse_bse_scrips(fx("bse_scrips.json"))
    refex = next(r for r in rows if r["scrip_cd"] == "532884")
    assert refex["isin"].startswith("INE") and refex["bse_symbol"]
    assert refex["status"] == "Active"


def test_parse_nse_equity_handles_padded_headers():
    rows = refdata.parse_nse_equity(fx("nse_equity.csv"))
    assert rows and all(r["symbol"] and r["isin"] for r in rows)


def test_resolver_maps_scrip_symbol_and_name(resolver):
    isin, sym = resolver.from_scrip(532884)  # Refex Industries
    assert isin and sym == "REFEX"
    assert resolver.from_nse_symbol("refex") == (isin, "REFEX")
    assert resolver.from_name("REFEX INDUSTRIES LTD.") == (isin, "REFEX")
    assert resolver.from_isin(isin) == (isin, "REFEX")


def test_resolver_unknowns(resolver):
    assert resolver.from_scrip("999999") == (None, None)
    assert resolver.from_name("") == (None, None)
    assert resolver.from_nse_symbol(None) == (None, None)


def test_norm_name_keeps_private_companies_apart():
    assert refdata.norm_name("Tata Steel Ltd.") == refdata.norm_name("TATA STEEL LIMITED")
    assert refdata.norm_name("Refex Industries Private Limited") != \
        refdata.norm_name("Refex Industries Limited")
    assert refdata.norm_name("A & B (formerly X Ltd) Limited") == "a and b"


def test_failed_refresh_keeps_cached_scrips(monkeypatch, resolver):
    import pytest

    from alphaprint.engine.filings import cli

    def refused(*_a, **_k):
        raise RuntimeError("403 after retries")

    monkeypatch.setattr(refdata, "refresh", refused)
    monkeypatch.setattr(refdata.Resolver, "load", classmethod(lambda cls, _s: resolver))
    assert cli._resolver(None, None, refresh=True) is resolver

    empty = refdata.Resolver.from_rows([], [])
    monkeypatch.setattr(refdata.Resolver, "load", classmethod(lambda cls, _s: empty))
    with pytest.raises(RuntimeError):
        cli._resolver(None, None, refresh=True)
