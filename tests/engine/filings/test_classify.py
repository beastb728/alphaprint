import pytest

from alphaprint.engine.filings import classify as c


@pytest.mark.parametrize(("sub", "subject", "body", "stage"), [
    ("Allotment of Equity Shares", "Refex Industries Ltd - Allotment",
     "Allotment of 50,00,000 equity shares on preferential basis to promoter group", "allotment"),
    ("Outcome of Board Meeting", "Board Meeting Outcome",
     ("The Board approved issue of 30,00,000 convertible warrants on a preferential basis at a "
      "price of Rs. 7.80 per warrant, subject to approval of shareholders"), "board_approval"),
    ("Outcome without intimation", "Board Meeting Outcome",
     ("Received in-principle approval from BSE for issue of 2,00,000 warrants on preferential "
      "basis"), "in_principle"),
    ("EGM", "Notice of Extra-Ordinary General Meeting",
     "Notice of the EGM to approve issue of equity shares on preferential basis", "egm_notice"),
    ("Voting Results", "Voting results of EGM",
     "Resolution for preferential issue of warrants passed with requisite majority",
     "shareholder_approval"),
])
def test_preferential_stages(sub, subject, body, stage):
    info = c.classify_preferential("Company Update", sub, subject, body)
    assert info is not None and info.stage == stage


def test_preferential_intimation_is_not_a_stage():
    info = c.classify_preferential(
        "Board Meeting", "Board Meeting", "Board Meeting Intimation",
        "meeting of the Board is scheduled to consider raising funds by preferential issue")
    assert info is not None and info.stage is None and info.note == "board_meeting_intimation"


@pytest.mark.parametrize("text", [
    "Statement of Deviation or Variation in utilisation of preferential issue proceeds",
    "Monitoring Agency report for the preferential issue",
    "Allotment of ESOP shares",
    "Issue of 8% cumulative redeemable preference shares",
    "Listing approval for equity shares allotted on preferential basis",
])
def test_not_preferential(text):
    assert c.classify_preferential("Company Update", "General", text, text) is None


def test_shares_price_extraction_indian_grouping():
    shares, price = c.extract_shares_price(
        "Allotment of 99,00,000 Equity Shares of face value of Rs. 10/- each at a Price of "
        "Rs. 15/- per Equity Share")
    assert shares == 9_900_000 and price == 15.0


def test_warrant_instrument_and_promoter_flag():
    info = c.classify_preferential("Company Update", "Allotment of Warrants", "Allotment",
                                   "allotment of 9,00,000 warrants on preferential basis to "
                                   "promoters")
    assert info.instrument == "warrant" and info.promoter_mentioned


def test_auditor_resignation():
    out = c.classify_auditor_resignation(
        "Resignation of Statutory Auditors", "Resignation of Statutory Auditor",
        "M/s ABC & Co., Chartered Accountants have resigned as statutory auditors citing "
        "non-receipt of information")
    assert out == {"auditor_name": "ABC & Co", "statutory": True}


@pytest.mark.parametrize(("sub", "subject", "body"), [
    ("General", "Resignation Of Internal Auditor", "resignation of the internal auditor"),
    ("General", "Disclosure under Regulation 30", "resignation letter of the Cost Auditor"),
    ("General", "Clarification/ Reason For Delay In Submission",
     "reason for delay in submission of information for the Resignation of Statutory Auditor"),
    ("Appointment of Statutory Auditor/s", "Appointment of Statutory Auditor",
     "appointment in place of the auditor"),
])
def test_not_auditor_resignation(sub, subject, body):
    assert c.classify_auditor_resignation(sub, subject, body) is None


@pytest.mark.parametrize(("text", "action", "rating"), [
    ("Intimation of Credit Rating upgradation to 'ICRA AA+' from 'ICRA AA' by ICRA Limited",
     "upgrade", "ICRA AA+"),
    ("CARE has revised the rating of bank facilities to CARE D", "default", "CARE D"),
    (("Issuer not cooperating, based on best-available information; Rating revised to "
      "'Crisil D Issuer not cooperating'"), "default", "CRISIL D"),
    ("Rating migrated to 'Crisil BB/Stable Issuer not cooperating'", "issuer_not_cooperating",
     "CRISIL BB"),
    ("India Ratings has placed the rating IND A+ on Rating Watch with Negative Implications",
     "watch_negative", "IND A+"),
    ("Acuite has reaffirmed its long-term rating of ACUITE AA- on the facilities", "reaffirm",
     "ACUITE AA-"),
    ("Ratings downgraded to 'Crisil BBB+ / Stable / Crisil A2 '", "downgrade", "CRISIL BBB+"),
    ("'Crisil AAA / Stable' assigned to Non Convertible Debentures", "new", "CRISIL AAA"),
    ("Ratings Reaffirmed; Commercial Paper Programme Withdrawn", "reaffirm", None),
    ("Rating Withdrawn", "withdrawn", None),
])
def test_rating_actions(text, action, rating):
    info = c.classify_rating_text(text)
    assert info.action == action
    assert info.new_rating == rating


def test_rating_tokens_ignore_ind_as_and_care_ratings_name():
    assert c.parse_ratings("prepared under IND AS by CARE Ratings Limited") == []
    assert c.parse_ratings("[ICRA]A+(Stable) and [ICRA]A1+") == ["ICRA A+", "ICRA A1+"]


def test_outlook_change_only_is_reaffirm():
    info = c.classify_rating_text("Credit rating outlook changed from Stable to Negative")
    assert info.action == "reaffirm" and info.outlook == "negative"


def test_notches_and_agency():
    assert c.notches("CRISIL AA", "CRISIL A+") == 2
    assert c.notches("CARE BBB-", "CARE BBB") == -1
    assert c.notches("CRISIL A1+", "CRISIL A1") is None
    assert c.detect_agency("rating assigned by Ind-Ra") == "India Ratings"


def test_is_rating_notice():
    assert c.is_rating_notice("Credit Rating", "x", None)
    assert c.is_rating_notice("General", "Revision in Credit Rating", None)
    assert not c.is_rating_notice("General", "Board meeting", "results")


@pytest.mark.parametrize(("text", "old", "new", "n"), [
    ("Intimation of Credit Rating upgradation to 'ICRA AA+' from 'ICRA AA' by ICRA Limited",
     "ICRA AA", "ICRA AA+", -1),
    ("CARE has revised the rating from CARE BBB- to CARE BB; Stable", "CARE BBB-", "CARE BB", 2),
    ("Rating reaffirmed at CRISIL A+/Stable", None, "CRISIL A+", None),
])
def test_old_rating_and_notches(text, old, new, n):
    info = c.classify_rating_text(text)
    assert (info.old_rating, info.new_rating, info.notches) == (old, new, n)
