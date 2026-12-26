import io
import json

import pytest

from alphaprint.core.models import EventType
from alphaprint.core.timeutil import ist
from alphaprint.engine.filings import bse, pdfs
from tests.engine.filings.conftest import FakeFetcher, FlakyFetcher, fx


def _tables(company: str) -> list:
    return json.loads(fx("pdf_allottee_tables.json"))[company]["tables"]


def _cats(items: list[dict]) -> dict[str, str]:
    return {i["name"]: i["category"] for i in items}


def test_category_column_with_spaced_hyphen():
    # 'Non- Promoter' (hyphen, then a space) must not read as 'Promoter'
    cats = _cats(pdfs.extract_allottees("", _tables("Aurionpro Solutions Ltd"))["allottees"])
    assert cats["Steadview Capital Mauritius Limited"] == "non_promoter"
    assert cats["Sundar Iyer"] == "non_promoter"
    assert pdfs.category_of("Non-\nPromoter") == "non_promoter"
    assert pdfs.category_of("Promoter & Promoter Group") == "promoter"


def test_mixed_promoter_and_investor_allottees():
    cats = _cats(pdfs.allottees_from_tables(_tables("Ester Industries Ltd")))
    assert cats["Arvind Singhania"] == "promoter"
    assert cats["RJ Corp Limited"] == "non_promoter"
    # three tables name the same two allottees; only the first has a category column
    kedia = pdfs.extract_allottees("", _tables("Associated Alcohols & Breweries Ltd"))
    assert _cats(kedia["allottees"]) == {"Anand Kumar Kedia": "promoter",
                                         "Prasann Kumar Kedia": "promoter"}
    assert kedia["allottees"][0]["shares"] == 450000


def test_key_value_tables_do_not_yield_names():
    table = [["Sr. No.", "Particulars", "Description"],
             ["1.", "Names of the Investors", "1) Sundar Iyer"],
             ["2.", "Issue price/ allotted price (in case of convertibles)", "Rs. 2,215"]]
    assert pdfs.allottees_from_tables([table]) == []


def test_promoter_inferred_from_text():
    text = json.loads(fx("pdf_allottee_tables.json"))["Ambuja Cements Ltd (text only)"]["text"]
    result = pdfs.extract_allottees(text, [])
    harmonia = next(a for a in result["allottees"] if a["name"].startswith("Harmonia"))
    assert harmonia["category"] == "promoter" and harmonia["category_inferred"]
    assert result["source"] == "pdf_text"


def _make_pdf(lines: list[str]) -> bytes:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    with matplotlib.rc_context({"pdf.fonttype": 42}):
        fig = plt.figure(figsize=(8.27, 11.69))
        for i, line in enumerate(lines):
            fig.text(0.05, 0.95 - i * 0.03, line, fontsize=9)
        buf = io.BytesIO()
        fig.savefig(buf, format="pdf")
        plt.close(fig)
    return buf.getvalue()


@pytest.fixture(scope="module")
def pref_pdf() -> bytes:
    return _make_pdf([
        "Sub: Allotment of equity shares on preferential basis",
        "The Board has approved allotment of 5,00,000 equity shares on preferential basis",
        "at a price of Rs. 120 per share. The name of the allottee is 'Alpha Capital Fund'.",
    ])


def test_parse_candidate_pdf(pref_pdf):
    ann = {"category": "Company Update", "subcategory": "Allotment of Equity Shares",
           "subject": "Announcement under Regulation 30 (LODR)-Allotment"}
    result, ok = pdfs.parse_for("candidate", pref_pdf, ann)
    assert ok and result["stage"] == "allotment"
    assert result["shares"] == 500000 and result["price"] == 120
    assert _cats(result["allottees"]) == {"Alpha Capital Fund": "non_promoter"}


def test_parse_rating_and_auditor_pdf():
    rating = _make_pdf(["CARE Ratings has revised the rating of the long term bank facilities",
                        "to CARE BB+; Stable (Downgraded from CARE BBB-; Stable)."])
    result, ok = pdfs.parse_for("rating", rating, {})
    assert ok and result["action"] == "downgrade" and result["new_rating"] == "CARE BB+"
    aud = _make_pdf(["We, M/s XYZ & Associates, Chartered Accountants, hereby resign as the",
                     "statutory auditors of the Company."])
    result, ok = pdfs.parse_for("auditor", aud, {})
    assert ok and result["auditor_name"].startswith("XYZ & Associates")


def test_queue_processes_candidates_and_rebuilds_events(lstore, resolver, pref_pdf, tmp_raw):
    rows = json.loads(fx("bse_ann_page.json"))["Table"]
    lstore.upsert_events(bse.parse_rows(rows, ist(2026, 12, 25, 10), resolver))
    pending = pdfs.pending(lstore, "candidate")
    ambuja = next(p for p in pending if "Ambuja" in (p["payload"]["company"] or ""))
    fake = FakeFetcher({ambuja["payload"]["attachment_url"]: pref_pdf})
    handled = pdfs.process(lstore, fake, "candidate", limit=None)
    assert ambuja["news_id"] in handled
    pdfs.rebuild_events(lstore, resolver, handled)
    ev = lstore.store.events(as_of=ist(2030, 1, 1), types=[EventType.PREFERENTIAL_ALLOTMENT.value])
    amb = ev[ev["natural_key"] == ambuja["news_id"]]
    assert len(amb) == 1
    payload = amb.iloc[0]["payload"]
    assert payload["classified_from"] == "attachment" and payload["stage"] == "allotment"
    # handled ids are not queued again; failed downloads are recorded, not retried forever
    assert ambuja["news_id"] not in {p["news_id"] for p in pdfs.pending(lstore, "candidate")}
    statuses = dict(lstore.execute("SELECT status, count(*) FROM fil_pdf GROUP BY 1"))
    assert statuses.pop("ok") == 1 and sum(statuses.values()) == len(handled) - 1
    # the useful PDF is kept as a PDF
    assert list(tmp_raw.glob(f"bse_pdf/*/*/*/{ambuja['news_id']}.pdf"))


def test_useless_attachment_keeps_text_only(lstore, resolver, tmp_raw):
    rows = json.loads(fx("bse_ann_page.json"))["Table"]
    lstore.upsert_events(bse.parse_rows(rows, ist(2026, 12, 25, 10), resolver))
    item = next(p for p in pdfs.pending(lstore, "candidate")
                if "Ambuja" in (p["payload"]["company"] or ""))
    other = _make_pdf(["Notice of the Annual General Meeting", "Ordinary business only."])
    fake = FakeFetcher({item["payload"]["attachment_url"]: other})
    pdfs.process(lstore, fake, "candidate", limit=None)
    assert not list(tmp_raw.glob(f"bse_pdf/*/*/*/{item['news_id']}.pdf"))
    texts = list(tmp_raw.glob(f"bse_pdf_text/*/*/*/{item['news_id']}_candidate.txt.gz"))
    assert texts
    import gzip
    assert "Annual General Meeting" in gzip.decompress(texts[0].read_bytes()).decode()


def test_network_failure_leaves_attachments_queued(lstore, resolver, tmp_raw):
    rows = json.loads(fx("bse_ann_page.json"))["Table"]
    lstore.upsert_events(bse.parse_rows(rows, ist(2026, 12, 25, 10), resolver))
    before = {p["news_id"] for p in pdfs.pending(lstore, "candidate")}
    assert before
    fake = FlakyFetcher({}, fail_on="https://", fails=10_000)
    assert pdfs.process(lstore, fake, "candidate", limit=None) == []
    assert {p["news_id"] for p in pdfs.pending(lstore, "candidate")} == before
    assert lstore.execute("SELECT count(*) FROM fil_pdf")[0][0] == 0


def test_oversized_download_is_skipped_unparsed(lstore, resolver, tmp_raw, monkeypatch):
    rows = json.loads(fx("bse_ann_page.json"))["Table"]
    lstore.upsert_events(bse.parse_rows(rows, ist(2026, 12, 25, 10), resolver))
    item = next(p for p in pdfs.pending(lstore, "candidate")
                if "Ambuja" in (p["payload"]["company"] or ""))
    monkeypatch.setattr(pdfs, "MAX_PARSE_BYTES", 10)
    monkeypatch.setattr(pdfs, "pdf_text_tables", lambda *a, **k: pytest.fail("parsed"))
    fake = FakeFetcher({item["payload"]["attachment_url"]: b"%PDF-1.4 more than ten bytes"})
    assert item["news_id"] in pdfs.process(lstore, fake, "candidate", limit=None)
    status, err = lstore.execute("SELECT status, error FROM fil_pdf WHERE news_id = ?",
                                 [item["news_id"]])[0]
    assert status == "skipped" and "too large" in err
    assert not list(tmp_raw.glob(f"bse_pdf/*/*/*/{item['news_id']}.pdf"))

