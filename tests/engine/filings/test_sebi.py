from datetime import date

from alphaprint.core.models import REQUIRED_PAYLOAD_KEYS, EventType
from alphaprint.core.timeutil import ist
from alphaprint.engine.filings import sebi
from alphaprint.engine.filings.common import done_keys
from alphaprint.engine.filings.refdata import Resolver
from tests.engine.filings.conftest import FakeFetcher, fx

FETCHED = ist(2026, 12, 25, 10, 0)


def _resolver():
    # A listed name for the linking logic (the RSS sample names Magnox Infraprojects Limited).
    return Resolver.from_rows([], [{"symbol": "MAGNOX", "isin": "INE000M01011",
                                    "name": "Magnox Infraprojects Limited"}])


def test_rss_keeps_only_orders():
    events = sebi.parse_rss(fx("sebi_rss.xml"), FETCHED, _resolver())
    assert events
    for e in events:
        assert "/enforcement/orders/" in e.payload["url"]
        assert set(REQUIRED_PAYLOAD_KEYS[EventType.SEBI_ORDER]) <= set(e.payload)
        assert e.event_type is EventType.SEBI_ORDER
    magnox = next(e for e in events if "Magnox" in e.payload["title"])
    assert magnox.isin == "INE000M01011" and magnox.symbol == "MAGNOX"
    assert magnox.payload["order_type"] == "final"
    assert magnox.payload["respondents"] == ["Jyotiranjan Panda"]
    assert magnox.natural_key == "106490"
    # listed on 24 Dec, collected on 25 Dec: end-of-day estimate
    assert magnox.first_public_at == ist(2026, 12, 24, 23, 59, 59) and magnox.pit_estimated


def test_order_types():
    assert sebi.order_type("Ex-Parte Interim Order in the matter of X") == "interim"
    assert sebi.order_type("Settlement Order in respect of Y") == "settlement"
    assert sebi.order_type("Adjudication Order in the matter of Z Limited") == "adjudication"
    assert sebi.order_type("Exemption Order in the matter of Naga Dhunseri Group Limited") == \
        "exemption"
    assert sebi.order_type("Confirmatory Order in the matter of Q") == "confirmatory"
    assert sebi.order_type("Order", smid=7) == "court"


def test_entities_from_title():
    ents = sebi.entities_from_title(
        "Adjudication Order in respect of Mr. A Kumar, M/s. B Traders Pvt. Ltd. and C Shah in "
        "the matter of dealings in the scrip of Bombay Dyeing and Manufacturing Company Limited")
    assert ents["matter"] == "Bombay Dyeing and Manufacturing Company Limited"
    assert "A Kumar" in ents["respondents"] and "C Shah" in ents["respondents"]
    assert "Bombay Dyeing and Manufacturing Company Limited" in ents["companies"]


def test_listing_parse_and_pdf_links():
    rows, total = sebi.parse_listing(fx("sebi_listing_smid2.html"))
    assert total == 6443 and len(rows) >= 5
    assert all(isinstance(d, date) for d, _, _ in rows)
    ev = sebi._order_event("Exemption Order in the matter of Centum Electronics Limited",
                           "https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/x.pdf",
                           date(2026, 12, 3), FETCHED, _resolver(), 2, "listing")
    assert ev.natural_key.endswith("x.pdf")


def test_listing_backfill_then_incremental(lstore):
    url = sebi.LIST_URL
    empty = b"<input type='hidden' name='totalpage' value=1 />#@#"
    fake = FakeFetcher({f"{url}?smid=2&page=-1": fx("sebi_listing_smid2.html"),
                        f"{url}?smid=2&page=1": empty})
    n = sebi.collect_listing(lstore, fake, _resolver(), date(2026, 1, 1), date(2026, 12, 31),
                             smids=[2])
    assert n >= 5 and len(fake.calls) == 2
    assert "smid2_complete" in done_keys(lstore, sebi.SRC_SEBI)
    sebi.collect_listing(lstore, fake, _resolver(), date(2026, 1, 1), date(2026, 12, 31),
                         smids=[2])
    assert len(fake.calls) == 3  # caught up after the first page
