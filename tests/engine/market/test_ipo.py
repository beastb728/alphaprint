from datetime import date
from pathlib import Path

import pytest

from alphaprint.core.timeutil import ist
from alphaprint.engine.market import ipo

FIX = Path(__file__).parents[2] / "fixtures" / "engine" / "market"


def _issues():
    return {i["symbol"]: i for i in ipo.parse_issue_list(
        (FIX / "ipo_past_issues_sample.json").read_bytes())}


def test_issue_list_keeps_equity_and_sme_only():
    issues = _issues()
    assert set(issues) == {"HYUNDAI", "WINNY", "SDE", "ELIN", "NMSTEEL"}
    h = issues["HYUNDAI"]
    assert h["board"] == "mainboard" and h["issue_price"] == 1960
    assert h["price_band_high"] == 1960 and h["listing_date"] == date(2024, 10, 22)
    assert issues["WINNY"]["board"] == "sme"
    assert issues["SDE"]["listing_date"] is None and issues["SDE"]["price_band_high"] == 98


def test_detail_gives_anchor_link_and_portion():
    d = ipo.parse_detail((FIX / "ipo_detail_HYUNDAI.json").read_bytes())
    assert d["anchor_link"] == "https://nsearchives.nseindia.com/content/ipo/ANCHOR_HYUNDAI.zip"
    assert d["anchor_shares"] == 42424890
    assert d["isin"] == "INE0V6F01027" and d["face_value"] == 10
    sme = ipo.parse_detail((FIX / "ipo_detail_WINNY_sme.json").read_bytes())
    assert sme["anchor_link"] is None and sme["anchor_shares"] is None


def test_anchor_pdf_tables():
    inv, method, newest = ipo.parse_anchor_zip(
        (FIX / "ANCHOR_HYUNDAI_2pages.zip").read_bytes(), allow_ocr=False)
    assert method == "table" and len(inv) == 25
    assert inv[0] == {"name": "GOVERNMENT OF SINGAPORE", "shares": 2074086,
                      "stated_category": None}
    assert inv[3]["name"] == "AMERICAN FUNDS INSURANCE SERIES NEW WORLD FUND"  # wrapped cell
    assert newest == ist(2024, 10, 14, 21, 6)


@pytest.mark.parametrize("name,cat", [
    ("GOVERNMENT OF SINGAPORE", "fpi"),
    ("AMERICAN FUNDS INSURANCE SERIES NEW WORLD FUND", "fpi"),
    ("FIAM GROUP TRUST FOR EMPLOYEE BENEFIT PLANS FIAM EMERGING MARKETS POOL", "fpi"),
    ("NAV CAPITAL VCC - NAV CAPITAL EMERGING STAR FUND", "fpi"),
    ("ICICI PRUDENTIAL BLUECHIP FUND", "mf"),
    ("HDFC TRUSTEE COMPANY LTD. A/C HDFC TOP 100 FUND", "mf"),
    ("SBI MAGNUM GLOBAL FUND", "mf"),
    ("NIPPON LIFE INDIA TRUSTEE LTD-A/C NIPPON INDIA SMALL CAP FUND", "mf"),
    ("HDFC LIFE INSURANCE COMPANY LIMITED", "insurance"),
    ("SBI LIFE INSURANCE CO. LTD", "insurance"),
    ("LIFE INSURANCE CORPORATION OF INDIA", "insurance"),
    ("ICICI PRUDENTIAL LIFE INSURANCE COMPANY LIMITED", "insurance"),
    ("NEGEN UNDISCOVERED VALUE FUND - AIF CATEGORY III", "other"),
    ("SHINE STAR BUILD CAP PRIVATE LIMITED", "other"),
    ("STICHTING DEPOSITARY APG EMERGING MARKETS EQUITY POOL", "fpi"),
    ("UI BVK KAPITALVERWALTUNGSGESELLSCHAFT MBH ON BEHALF OF X", "fpi"),
    ("BNP PARIBAS FINANCIAL MARKETS - ODI", "fpi"),
    ("UPS GROUP TRUST", "fpi"),
    ("Kotak Debt Hybrid", "mf"),
    ("NPS TRUST- A/C HDFC PENSION MANAGEMENT COMPANY LIMITED", "other"),
    ("KOTAK MAHINDRA BANK LIMITED", "other"),
])
def test_categorise(name, cat):
    assert ipo.categorise(name)[0] == cat


def test_stated_category_wins():
    assert ipo.categorise("SOMETHING FUND", "Mutual Fund") == ("mf", "stated")
    assert ipo.categorise("X", "FPI") == ("fpi", "stated")


def test_lockin_dates():
    allot, l30, l90 = ipo.lockin_dates(date(2024, 10, 22), date(2024, 10, 17))
    assert allot == date(2024, 10, 18)  # two weekdays before a Tuesday listing
    assert l30 == date(2024, 11, 17) and l90 == date(2025, 1, 16)
    allot, _, _ = ipo.lockin_dates(None, date(2026, 12, 24))
    assert allot == date(2026, 12, 25)  # issue close + 1 weekday while unlisted


def test_build_event_payload_and_pit():
    issue = _issues()["HYUNDAI"]
    detail = ipo.parse_detail((FIX / "ipo_detail_HYUNDAI.json").read_bytes())
    inv, method, newest = ipo.parse_anchor_zip(
        (FIX / "ANCHOR_HYUNDAI_2pages.zip").read_bytes(), allow_ocr=False)
    ev = ipo.build_event(issue, detail, inv, method, newest, ist(2026, 12, 25, 12))
    p = ev.payload
    assert ev.event_type.value == "ipo_anchor" and ev.symbol == "HYUNDAI"
    assert ev.isin == "INE0V6F01027"
    assert ev.first_public_at == ist(2024, 10, 14, 21, 36) and ev.pit_estimated
    assert p["listing_date"] == "2024-10-22" and p["lockin_30_end"] == "2024-11-17"
    assert p["anchor_shares"] == 42424890
    assert p["issue_size_cr"] == pytest.approx((99769810 + 42424890) * 1960 / 1e7, rel=1e-6)
    assert {a["category"] for a in p["anchor_investors"]} <= {"fpi", "mf", "insurance", "other"}
    assert p["fpi_share"] + p["mf_share"] == pytest.approx(1.0)
    assert 0 < p["parse_coverage"] < 1  # 2 of 18 pages in the fixture


def test_no_anchor_book_gives_no_event():
    issue = _issues()["WINNY"]
    detail = ipo.parse_detail((FIX / "ipo_detail_WINNY_sme.json").read_bytes())
    assert ipo.build_event(issue, detail, [], "no_anchor", None, ist(2026, 1, 1)) is None


def test_text_fallback_parses_simple_rows():
    text = ("1 ALPHA FUND LP 1,00,000 10.00% 100 1,00,00,000\n"
            "MULTI LINE INVESTOR\n2 NAME PART 50,000 5.00% 100 50,00,000\n")
    rows = ipo.rows_from_text(text)
    assert [r["shares"] for r in rows] == [100000, 50000]
    assert rows[1]["name"] == "MULTI LINE INVESTOR NAME PART"


def test_ocr_rows_from_scanned_anchor_letter():
    """tesseract output of a scanned allotment letter (SDE, Dec 2026): names are approximate,
    shares exact; the parse covers most of the 15,39,05,452 anchor shares."""
    rows = ipo.rows_from_ocr((FIX / "anchor_SDE_ocr.txt").read_text())
    assert len(rows) >= 30
    total = sum(r["shares"] for r in rows)
    assert 0.8 < total / 153905452 <= 1.0
    first = rows[0]
    assert first["shares"] == 3671541 and "NIPPON" in first["name"]
    assert ipo.categorise(first["name"])[0] == "mf"
    assert not any("TOTAL" in r["name"].upper() for r in rows)


def test_noisy_text_layer_sme_letter():
    """KN Agri (SME, Mar 2022): a scan with an embedded OCR text layer; 3 anchors."""
    rows = ipo.rows_from_ocr((FIX / "anchor_KNAGRI_textlayer.txt").read_text())
    assert [r["shares"] for r in rows] == [400000, 537600, 936000]
    assert sum(r["shares"] for r in rows) == 1873600


def test_listing_date_prefers_issue_list():
    issue = dict(_issues()["ELIN"])
    detail = {"listing_date": date(2025, 12, 9)}  # e.g. a later migration to the mainboard
    row = ipo._calendar_row(issue, detail, None, "no_anchor")
    assert row["listing_date"] == date(2022, 12, 30)


def test_ocr_rows_use_stated_total_to_pick_the_share_column():
    text = ("1 NAV CAPITAL VCC 2,30,400 14.29% 54 1,24,41,600\n"
            "2 AIDOS INDIA FUND 3,45,600 21.43% 54 1,86,62,400\n"
            "3 GARBLED ROW 9,99 7.14% 54 6,2O,000\n")
    rows = ipo.rows_from_ocr(text, anchor_total=1612800)
    assert [r["shares"] for r in rows] == [230400, 345600, round(0.0714 * 1612800)]
    assert rows[2].get("shares_from_pct") and not rows[0].get("shares_from_pct")


def test_check_rows_dedupes_repeated_scheme_tables():
    inv = [{"name": "HDFC MF A/C X", "shares": 100}, {"name": "FPI ONE", "shares": 300},
           {"name": "HDFC MF A/C X", "shares": 100}, {"name": "JUNK", "shares": 10_000}]
    rows, status = ipo.check_rows(inv, anchor_total=400)
    assert [r["shares"] for r in rows] == [100, 300] and status == "ok"
    # a repeated mutual-fund table with OCR-mangled names: cut where the book is complete
    rows, status = ipo.check_rows([{"name": "A", "shares": 300}, {"name": "B", "shares": 100},
                                   {"name": "A2", "shares": 300}], 400)
    assert status == "truncated" and [r["name"] for r in rows] == ["A", "B"]
    _, status = ipo.check_rows([{"name": "A", "shares": 600}, {"name": "B", "shares": 700}],
                               1000)
    assert status == "over"


def test_price_anchored_rows_without_percent_column():
    """Paradeep Phosphates (May 2022) OCR: the % column has no '%' sign; rows carry the price."""
    text = ("ICICI PRUDENTIAL\nVALUE DISCOVERY 1,14,28,550 10.65 42.00 47,99,99, 100.00\nFUND\n"
            "SBI MULTICAP FUND 97,61,850 | aid) 42.00 40,99,97,700.00\n")
    rows = ipo.rows_from_price_lines(text, 107266533, 42.0)
    assert [r["shares"] for r in rows] == [11428550, 9761850]
    assert ipo.categorise(rows[1]["name"])[0] == "mf"


def test_table_header_without_a_plain_share_column():
    """SBI Funds (Jul 2026): the only 'share' header cell is '% of anchor portion'."""
    tables = [[["Sr", "Name of Anchor", "No. of Equity", "% of anchor share portion"],
               ["1", "ALPHA FUND LP", "1,000", "10%"]]]
    rows = ipo.rows_from_tables(tables)
    assert rows == [{"name": "ALPHA FUND LP", "shares": 1000, "stated_category": None}]
