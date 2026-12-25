import json
from datetime import date

from alphaprint.core.models import REQUIRED_PAYLOAD_KEYS, EventType
from alphaprint.core.timeutil import ist
from alphaprint.engine.filings import ratings
from tests.engine.filings.conftest import FakeFetcher, fx


def _records(resolver):
    docs, found = ratings.parse_listing(fx("crisil_listing.json"))
    assert found == len(docs)
    return ratings.rows_to_records(docs, resolver)


def test_heading_actions_and_listed_mapping(resolver):
    recs = {r["company_name"]: r for r in _records(resolver)}
    assert recs["Saatvik Green Energy Limited"]["action"] == "downgrade"
    assert recs["Saatvik Green Energy Limited"]["new_rating"] == "CRISIL BBB+"
    assert recs["Tata Chemicals Limited"]["action"] == "reaffirm"
    assert recs["IIFL Finance Limited"]["action"] == "reaffirm"  # one programme withdrawn
    assert recs["Beta Drugs Limited"]["action"] == "issuer_not_cooperating"
    assert recs["Poddar Pigments Limited"]["outlook"] == "negative"
    assert recs["Tata Chemicals Limited"]["isin"]
    private = [r for r in recs.values() if "Private Limited" in r["company_name"]]
    assert private and all(r["isin"] is None for r in private)


def test_securitisation_trusts_are_not_the_originators_rating(resolver):
    trust = next(r for r in _records(resolver) if r["heading"].startswith("Shri Trust"))
    assert trust["company_name"] == "Sundaram Finance Limited"
    assert not trust["about_issuer"] and trust["isin"] is None


def test_events_point_in_time(resolver):
    recs = _records(resolver)
    late = ratings.records_to_events(recs, ist(2026, 12, 25, 11, 0))
    assert late and all(e.pit_estimated for e in late)
    for e in late:
        assert set(REQUIRED_PAYLOAD_KEYS[EventType.RATING_ACTION]) <= set(e.payload)
        assert e.first_public_at == ist(e.event_date.year, e.event_date.month, e.event_date.day,
                                        23, 59, 59)
        assert e.payload["agency"] == "CRISIL"
    # seen live on the rating day: the fetch time is exact
    day = recs[0]["rating_date"]
    live = ratings.records_to_events([recs[0]], ist(day.year, day.month, day.day, 18, 0))
    if live:
        assert not live[0].pit_estimated
        assert live[0].first_public_at == ist(day.year, day.month, day.day, 18, 0)


def test_collect_pages_with_slice_bounds(lstore, resolver, monkeypatch):
    monkeypatch.setattr(ratings, "PAGE", 5)
    docs = json.loads(fx("crisil_listing.json"))["docs"]
    page1 = json.dumps({"docs": docs[:5], "numFound": len(docs)}).encode()
    page2 = json.dumps({"docs": docs[5:], "numFound": len(docs)}).encode()
    fake = FakeFetcher({"start=0&limit=5&": page1, "start=5&limit=10&": page2})
    ratings.collect(lstore, fake, resolver, date(2026, 12, 1), date(2026, 12, 8))
    assert len(fake.calls) == 2
    n = lstore.execute("SELECT count(*) FROM fil_crisil_rationales")[0][0]
    assert n == len(docs)
