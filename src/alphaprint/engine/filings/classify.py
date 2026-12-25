"""Rule-based classification of exchange announcements and rating headlines.

Pure functions on text, so they are easy to test and re-run. Three families:
- preferential allotments: stage (board_approval, egm_notice, shareholder_approval,
  in_principle, allotment), instrument, shares, price, promoter participation;
- statutory auditor resignations with the auditor's name;
- credit-rating notices: agency, normalised action and the rating itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# -- preferential allotments ----------------------------------------------------------------

_PREF = re.compile(
    r"preferential\s+(basis|issue|issuance|allotment|offer|placement|route)"
    r"|on\s+(a\s+)?preferential"
    r"|preferential\s+(equity|warrant|convertible)", re.IGNORECASE)
_PREF_EXCLUDE = re.compile(
    r"statement\s+of\s+deviation|monitoring\s+agency|deviation\s*(&|and)\s*variation"
    r"|reg(ulation)?\.?\s*32\b|utili[sz]ation\s+of\s+(issue\s+)?proceeds|\besop\b|\besps\b"
    r"|trading\s+approval|listing\s+approval|listing\s+of\s+(equity\s+)?shares", re.IGNORECASE)
_IN_PRINCIPLE = re.compile(r"in[-\s]?principle\s+approval", re.IGNORECASE)
_ALLOT = re.compile(r"\ballot(ment|ted|s)?\b", re.IGNORECASE)
_NOT_YET = re.compile(
    r"subject\s+to\s+(the\s+)?(approval|consent)|approval\s+of\s+(the\s+)?(members|shareholders)"
    r"|\bto\s+consider\b|\bproposed\b|seek(ing)?\s+(the\s+)?approval|to\s+be\s+held", re.IGNORECASE)
_SH_APPROVAL = re.compile(
    r"voting\s+results?|scrutini[sz]er|passed\s+(with\s+(the\s+)?requisite\s+majority|by\s+"
    r"(the\s+)?(members|shareholders))|approved\s+by\s+(the\s+)?(members|shareholders)"
    r"|proceedings\s+of\s+(the\s+)?(extra[-\s]?ordinary|egm)|outcome\s+of\s+(the\s+)?(egm|"
    r"extra[-\s]?ordinary|postal\s+ballot)", re.IGNORECASE)
_EGM_NOTICE = re.compile(
    r"notice\s+(of|convening|for)\s+(the\s+)?(\w+\s+)?(extra[-\s]?ordinary\s+general\s+meeting|egm"
    r"|postal\s+ballot)|egm\s+notice|postal\s+ballot\s+notice|notice\s+of\s+postal", re.IGNORECASE)
_BOARD_OUTCOME = re.compile(
    r"outcome\s+of\s+(the\s+)?(board|meeting\s+of\s+(the\s+)?board)|board\s+(of\s+directors\s+)?"
    r"(has|have)?\s*(approved|considered\s+and\s+approved)|approved\s+(the\s+)?(raising|issue|"
    r"issuance|proposal)", re.IGNORECASE)
_INTIMATION = re.compile(
    r"\bto\s+consider\b|board\s+meeting\s+(intimation|to\s+be\s+held|on\s+\w+\s+\d)"
    r"|intimation\s+of\s+(the\s+)?board\s+meeting|prior\s+intimation", re.IGNORECASE)

_QTY = re.compile(
    r"(?<![\d.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.\d+)?\s*(?:\([^)]{0,80}\)\s*)?"
    r"(?:fully\s+(?:paid[-\s]?up\s+)?|partly\s+paid\s+)?"
    r"(?:convertible\s+)?(equity\s+shares|warrants|shares)", re.IGNORECASE)
_PRICE = re.compile(
    r"(?:at\s+(?:a|an)?\s*(?:issue\s+|offer\s+)?price\s+of|at\s+(?:a\s+)?premium\s+of|@|at)\s*"
    r"(?:rs\.?|inr|₹)\s*([\d,]+(?:\.\d+)?)", re.IGNORECASE)
_PROMOTER = re.compile(r"\bpromoters?\b", re.IGNORECASE)
_NON_PROMOTER = re.compile(r"non\s*[-–]?\s*promoters?|public\s+category|\bpublic\b",
                           re.IGNORECASE)


@dataclass(slots=True)
class PrefInfo:
    stage: str | None              # None: preferential, but not a stage event (intimation etc.)
    instrument: str
    shares: float | None
    price: float | None
    promoter_mentioned: bool
    non_promoter_mentioned: bool
    note: str = ""


def is_preferential(text: str) -> bool:
    return bool(_PREF.search(text)) and not _PREF_EXCLUDE.search(text)


def classify_preferential(category: str | None, subcategory: str | None, subject: str | None,
                          body: str | None) -> PrefInfo | None:
    text = " ".join(x for x in (subcategory, subject, body) if x)
    sub = (subcategory or "").lower()
    if not (is_preferential(text) or ("preferential" in sub and not _PREF_EXCLUDE.search(text))):
        return None
    head = " ".join(x for x in (subcategory, subject) if x)
    instrument = "warrant" if re.search(r"warrant", text, re.IGNORECASE) else "equity"
    shares, price = extract_shares_price(text)
    stage: str | None
    note = ""
    if _IN_PRINCIPLE.search(text):
        stage = "in_principle"
    elif "allotment" in sub or (_ALLOT.search(head) and not _NOT_YET.search(head)):
        stage = "allotment"
    elif _SH_APPROVAL.search(text):
        stage = "shareholder_approval"
    elif _EGM_NOTICE.search(text) or ((category or "").lower() == "agm/egm"
                                      and re.search(r"notice", text, re.IGNORECASE)):
        stage = "egm_notice"
    elif _INTIMATION.search(head) and not _BOARD_OUTCOME.search(head):
        stage, note = None, "board_meeting_intimation"
    elif _BOARD_OUTCOME.search(text) or "outcome" in sub:
        stage = "board_approval"
    elif _ALLOT.search(text) and not _NOT_YET.search(text):
        stage = "allotment"
    elif _INTIMATION.search(text):
        stage, note = None, "board_meeting_intimation"
    else:
        stage, note = None, "unclassified_preferential"
    return PrefInfo(stage=stage, instrument=instrument, shares=shares, price=price,
                    promoter_mentioned=bool(_PROMOTER.search(text)),
                    non_promoter_mentioned=bool(_NON_PROMOTER.search(text)), note=note)


def extract_shares_price(text: str) -> tuple[float | None, float | None]:
    shares = None
    for m in _QTY.finditer(text):
        v = float(m.group(1).replace(",", ""))
        if v >= 100:  # skip "1 equity share", face values
            shares = v
            break
    price = None
    m = _PRICE.search(text)
    if m:
        try:
            price = float(m.group(1).replace(",", "").rstrip("."))
        except ValueError:
            price = None
    return shares, price


# -- auditor resignations -------------------------------------------------------------------

_RESIGN = re.compile(r"resign", re.IGNORECASE)
_AUDITOR = re.compile(r"auditor", re.IGNORECASE)
_OTHER_AUDITOR = re.compile(r"(internal|secretarial|cost|branch|concurrent|tax)\s+auditor", re.IGNORECASE)
_STATUTORY = re.compile(r"statutory\s+auditor", re.IGNORECASE)
_FIRM = re.compile(
    r"M/?s\.?\s*([A-Z][A-Za-z0-9&.,'\- ]{2,90}?"
    r"(?:LLP|L\.L\.P\.|&\s*Co\.?|and\s+Co(?:mpany)?\.?|&\s*Associates|Associates|Chartered\s+"
    r"Accountants))", re.DOTALL)


def classify_auditor_resignation(subcategory: str | None, subject: str | None,
                                 body: str | None) -> dict[str, Any] | None:
    text = " ".join(x for x in (subcategory, subject, body) if x)
    head = " ".join(x for x in (subcategory, subject) if x)
    if not (_RESIGN.search(text) and _AUDITOR.search(text)):
        return None
    if not (_RESIGN.search(head) or "auditor" in (subcategory or "").lower()):
        return None
    statutory = bool(_STATUTORY.search(text))
    if _OTHER_AUDITOR.search(text) and not statutory:
        return None
    if re.search(r"appoint", head, re.IGNORECASE) and not _RESIGN.search(head):
        return None
    if re.search(r"clarification|reason\s+for\s+(the\s+)?delay", head, re.IGNORECASE):
        return None
    m = _FIRM.search(text)
    name = re.sub(r"\s+", " ", m.group(1)).strip(" ,.") if m else "unknown"
    return {"auditor_name": name, "statutory": statutory or "statutory" in text.lower()}


# -- credit ratings -------------------------------------------------------------------------

AGENCIES = {
    "crisil": "CRISIL",
    "icra": "ICRA",
    "care": "CARE",
    "careedge": "CARE",
    "india ratings": "India Ratings",
    "ind-ra": "India Ratings",
    "indra": "India Ratings",
    "fitch": "India Ratings",
    "brickwork": "Brickwork",
    "bwr": "Brickwork",
    "acuite": "Acuite",
    "acuité": "Acuite",
    "smera": "Acuite",
    "infomerics": "Infomerics",
    "ivr": "Infomerics",
}
_TOKEN_AGENCY = {"CRISIL": "CRISIL", "ICRA": "ICRA", "CARE": "CARE", "IND": "India Ratings",
                 "BWR": "Brickwork", "ACUITE": "Acuite", "IVR": "Infomerics"}
_RATING = re.compile(
    r"(?<![A-Za-z])\[?(CRISIL|ICRA|CARE|IND|BWR|ACUITE|IVR)\]?\s*"
    r"(AAA|AA|BBB|BB|A1|A2|A3|A4|A|B|C|D)(\+|-|–)?(?![A-Za-z0-9])"
    r"((?:\s*\((?:SO|CE)\))?)", re.IGNORECASE)
_SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB", "BB-",
          "B+", "B", "B-", "C+", "C", "C-", "D"]

_ACTION_RULES: list[tuple[str, re.Pattern]] = [
    ("issuer_not_cooperating", re.compile(
        r"not\s+co-?operat|non[-\s]?co-?operat|\bINC\b|issuer\s+non", re.IGNORECASE)),
    ("downgrade", re.compile(r"downgrad|revised\s+downward|lowered|downward\s+revision", re.IGNORECASE)),
    ("watch_negative", re.compile(
        r"watch\s+with\s+negative|watch\s+negative|negative\s+implications|credit\s+watch\s+"
        r"negative", re.IGNORECASE)),
    ("upgrade", re.compile(r"upgrad|revised\s+upward|upward\s+revision", re.IGNORECASE)),
    ("watch_positive", re.compile(r"watch\s+with\s+positive|positive\s+implications", re.IGNORECASE)),
    ("withdrawn", re.compile(r"withdr[ae]w", re.IGNORECASE)),
    ("new", re.compile(r"\bassign|\bnew\s+rating|\bfresh\s+rating", re.IGNORECASE)),
    ("reaffirm", re.compile(r"re-?affirm|\bretain|\bmaintain|continues\s+to|unchanged|confirmed",
                            re.IGNORECASE)),
]
# A reaffirmed issuer with one instrument withdrawn or newly assigned is still a reaffirmation.
ACTION_PRIORITY = ["default", "issuer_not_cooperating", "downgrade", "watch_negative", "upgrade",
                   "watch_positive", "reaffirm", "new", "withdrawn"]
_OUTLOOK = re.compile(
    r"outlook\s+(?:revised|changed)\s+(?:from\s+['‘’\"]?\w+['‘’\"]?\s+)?to\s+['‘’\"]?(\w+)",
    re.IGNORECASE)


@dataclass(slots=True)
class RatingInfo:
    agency: str | None
    action: str | None
    new_rating: str | None
    ratings: list[str] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    issuer_not_cooperating: bool = False
    outlook: str | None = None
    old_rating: str | None = None
    notches: int | None = None  # positive = downgraded by that many notches


def _token(m: re.Match) -> str:
    agency = m.group(1).upper()
    grade = m.group(2).upper() + (m.group(3) or "").replace("–", "-")
    return f"{agency} {grade}{(m.group(4) or '').strip()}"


def parse_ratings(text: str) -> list[str]:
    return [_token(m) for m in _RATING.finditer(text)]


_FROM_BEFORE = re.compile(r"\bfrom\s*[\W_]*$", re.IGNORECASE)


def split_old_new(text: str) -> tuple[str | None, str | None]:
    """('revised from CARE BBB to CARE A-' or 'to ICRA AA+ from ICRA AA') -> (old, new): a
    rating right after 'from' is the old one; the first other rating is the new one."""
    old = new = None
    for m in _RATING.finditer(text):
        if _FROM_BEFORE.search(text[max(0, m.start() - 20):m.start()]):
            old = old or _token(m)
        else:
            new = new or _token(m)
    return old, new


def rating_grade(rating: str | None) -> str | None:
    """'CRISIL AA-' -> 'AA-'; short-term scales return None for notch arithmetic."""
    if not rating:
        return None
    g = rating.split()[-1].replace("(SO)", "").replace("(CE)", "").strip()
    return g if g in _SCALE else None


def notches(old: str | None, new: str | None) -> int | None:
    """Positive = downgrade by that many notches."""
    a, b = rating_grade(old), rating_grade(new)
    if a is None or b is None:
        return None
    return _SCALE.index(b) - _SCALE.index(a)


def detect_agency(text: str) -> str | None:
    low = text.lower()
    tokens = parse_ratings(text)
    if tokens:
        return _TOKEN_AGENCY.get(tokens[0].split()[0].upper())
    for key, name in AGENCIES.items():
        if re.search(rf"(?<![a-z]){re.escape(key)}(?![a-z])", low):
            return name
    return None


def classify_rating_text(text: str, agency: str | None = None) -> RatingInfo:
    ratings = parse_ratings(text)
    agency = agency or detect_agency(text)
    actions = []
    if any(rating_grade(r) == "D" for r in ratings):
        actions.append("default")
    inc = False
    for name, pat in _ACTION_RULES:
        if pat.search(text):
            actions.append(name)
            if name == "issuer_not_cooperating":
                inc = True
    action = next((a for a in ACTION_PRIORITY if a in actions), None)
    m = _OUTLOOK.search(text)
    outlook = m.group(1).lower() if m else None
    if action is None and outlook in ("negative", "positive", "stable"):
        action = "reaffirm"  # outlook change with the rating itself unchanged
    old, new = split_old_new(text)
    new = new or (ratings[0] if ratings else None)
    n = notches(old, new) if old and new and old.split()[0] == new.split()[0] else None
    return RatingInfo(agency=agency, action=action, new_rating=new, ratings=ratings,
                      actions=actions, issuer_not_cooperating=inc, outlook=outlook,
                      old_rating=old, notches=n)


def is_rating_notice(subcategory: str | None, subject: str | None, body: str | None) -> bool:
    sub = (subcategory or "").lower()
    if "credit rating" in sub or "rating" == sub.strip():
        return True
    head = " ".join(x for x in (subcategory, subject) if x)
    if re.search(r"credit\s+rating|rating\s+rationale|revision\s+in\s+rating|rating\s+action",
                 head, re.IGNORECASE):
        return True
    text = " ".join(x for x in (subject, body) if x)
    return bool(re.search(r"credit\s+rating", text, re.IGNORECASE) and parse_ratings(text))
