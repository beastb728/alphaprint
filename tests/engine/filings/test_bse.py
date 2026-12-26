import json
from datetime import date

from alphaprint.core.models import REQUIRED_PAYLOAD_KEYS, EventType
from alphaprint.core.timeutil import ist
from alphaprint.engine.filings import bse
from alphaprint.engine.filings.common import done_keys, parse_iso_ist
from tests.engine.filings.conftest import FakeFetcher, FlakyFetcher, fx

FETCHED = ist(2026, 12, 25, 10, 0)


def _rows():
    return json.loads(fx("bse_ann_page.json"))["Table"]


def _events(resolver, cache=None):
    return bse.parse_rows(_rows(), FETCHED, resolver, cache)


def _by(events, etype, needle):
    return [e for e in events if e.event_type is etype and needle in (e.payload["subject"] or "")]


def test_every_row_is_an_announcement_with_dissemination_time(resolver):
    events = _events(resolver)
    anns = [e for e in events if e.event_type is EventType.ANNOUNCEMENT]
    assert len(anns) == len(_rows())
    for e in anns:
        raw = e.payload["raw"]
        assert e.first_public_at == parse_iso_ist(raw["DissemDT"])
        assert not e.pit_estimated and e.exchange == "BSE"
        assert set(REQUIRED_PAYLOAD_KEYS[EventType.ANNOUNCEMENT]) <= set(e.payload)
        assert e.natural_key == raw["NEWSID"]


def test_scrip_mapping_and_unmapped_fallback(resolver):
    events = _events(resolver)
    refex = _by(events, EventType.ANNOUNCEMENT, "Refex Industries")[0]
    assert refex.symbol == "REFEX" and refex.isin
    unmapped = next(e for e in events if e.natural_key == "00000000-test-unmapped-scrip")
    assert unmapped.isin is None and unmapped.symbol == "BSE:999999"


def test_attachment_urls():
    his = {"ATTACHMENTNAME": "a.pdf", "PDFFLAG": 1}
    live = {"ATTACHMENTNAME": "b.pdf", "PDFFLAG": 0}
    assert bse.attachment_url(his).endswith("/AttachHis/a.pdf")
    assert bse.attachment_url(live).endswith("/AttachLive/b.pdf")
    assert bse.attachment_url({"ATTACHMENTNAME": ""}) is None


def test_preferential_events(resolver):
    events = _events(resolver)
    prefs = [e for e in events if e.event_type is EventType.PREFERENTIAL_ALLOTMENT]
    stages = {e.payload["company"]: e.payload["stage"] for e in prefs}
    assert stages["Refex Industries Ltd"] == "allotment"
    assert stages["Chothani Foods Ltd"] == "in_principle"
    for e in prefs:
        assert set(REQUIRED_PAYLOAD_KEYS[EventType.PREFERENTIAL_ALLOTMENT]) <= set(e.payload)
        assert e.payload["allottees_source"] == "pending_pdf"
        assert e.payload["instrument"] in ("equity", "warrant")
    ann = next(e for e in events if e.event_type is EventType.ANNOUNCEMENT
               and e.natural_key == prefs[0].natural_key)
    assert "preferential_allotment" in ann.payload["classified_as"]


def test_auditor_and_rating_events(resolver):
    events = _events(resolver)
    aud = [e for e in events if e.event_type is EventType.AUDITOR_RESIGNATION]
    assert [e.payload["company"] for e in aud] == ["Rajeshwari Cans Ltd"]
    ratings = [e for e in events if e.event_type is EventType.RATING_ACTION]
    actions = {(e.payload["agency"], e.payload["action"], e.payload["new_rating"])
               for e in ratings}
    assert ("ICRA", "upgrade", "ICRA AA+") in actions
    assert ("Acuite", "reaffirm", "ACUITE AA-") in actions
    notices = [e for e in events if e.event_type is EventType.ANNOUNCEMENT
               and "rating_notice" in e.payload["classified_as"]]
    assert notices  # 'Revision in Credit Rating' without details stays a notice


def test_pdf_cache_folds_in(resolver):
    rows = _rows()
    ambuja = next(r for r in rows if "Ambuja" in r["NEWSSUB"])
    notice = next(r for r in rows if "Revision in Credit Rating" in (r.get("MORE") or "")
                  or "Revision in Credit Rating" in (r.get("HEADLINE") or ""))
    refex = next(r for r in rows if "Refex" in r["NEWSSUB"])
    cache = {
        "candidate": {ambuja["NEWSID"]: {
            "is_pref": True, "stage": "allotment", "instrument": "equity", "source": "pdf_text",
            "shares": 212030758.0, "price": 418.87,
            "allottees": [{"name": "Harmonia Trade and Investment Limited",
                           "category": "promoter", "category_inferred": True}]}},
        "rating": {notice["NEWSID"]: {"agency": "CARE", "action": "downgrade",
                                      "new_rating": "CARE BB+", "ratings": ["CARE BB+"],
                                      "actions": ["downgrade"]}},
        "pref": {refex["NEWSID"]: {"source": "pdf_table", "shares": None, "price": 100.0,
                                   "allottees": [{"name": "X", "category": "non_promoter"}]}},
    }
    events = _events(resolver, cache)
    amb = next(e for e in events if e.event_type is EventType.PREFERENTIAL_ALLOTMENT
               and e.natural_key == ambuja["NEWSID"])
    assert amb.payload["classified_from"] == "attachment"
    assert amb.payload["promoter_participation"] is True
    rating = next(e for e in events if e.event_type is EventType.RATING_ACTION
                  and e.natural_key == notice["NEWSID"])
    assert rating.payload["rating_source"] == "bse_announcement_pdf"
    assert rating.payload["action"] == "downgrade"
    ref = next(e for e in events if e.event_type is EventType.PREFERENTIAL_ALLOTMENT
               and e.natural_key == refex["NEWSID"])
    assert ref.payload["allottees_source"] == "pdf_table"
    assert ref.payload["promoter_participation"] is False
    assert ref.payload["price"] == 100.0


def test_collect_pages_through_a_day(lstore, resolver, tmp_raw):
    page = json.loads(fx("bse_ann_page.json"))
    rows = page["Table"]
    p1 = {"Table": rows[:10], "Table1": [{"ROWCNT": 60}]}
    p2 = {"Table": rows[10:], "Table1": [{"ROWCNT": 60}]}
    fake = FakeFetcher({"pageno=1&": json.dumps(p1).encode(),
                        "pageno=2&": json.dumps(p2).encode()})
    n = bse.collect(lstore, fake, resolver, date(2024, 3, 28), date(2024, 3, 28))
    assert len(fake.calls) == 2
    assert n >= len(rows)
    assert done_keys(lstore, bse.SRC_ANN) == {"2024-03-28"}
    assert len(list(tmp_raw.glob("bse_ann/*/*/*/ann_20240328_p*.json"))) == 2
    # reparse from the raw pages reproduces the same events
    before = lstore.execute("SELECT count(*) FROM events")[0][0]
    lstore.execute("DELETE FROM events")
    bse.reparse(lstore, resolver)
    assert lstore.execute("SELECT count(*) FROM events")[0][0] == before


def test_collect_retries_a_failed_day_at_the_end(lstore, resolver, tmp_raw):
    rows = _rows()[:10]
    page = json.dumps({"Table": rows, "Table1": [{"ROWCNT": len(rows)}]}).encode()
    # Both tries of 27 March time out on the first pass; the retry pass at the end gets it.
    fake = FlakyFetcher({"pageno=1&": page}, fail_on="strPrevDate=20240327", fails=2)
    bse.collect(lstore, fake, resolver, date(2024, 3, 26), date(2024, 3, 28), newest_first=True)
    assert done_keys(lstore, bse.SRC_ANN) == {"2024-03-26", "2024-03-27", "2024-03-28"}
    order = [c.split("strPrevDate=")[1][:8] for c in fake.calls]
    assert order == ["20240328", "20240327", "20240327", "20240326", "20240327"]
