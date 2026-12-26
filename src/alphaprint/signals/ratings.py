"""Indian credit-rating scales (CRISIL, ICRA, CARE, India Ratings, Brickwork, Acuite, Infomerics)
parsed to ranks so downgrades can be measured in notches."""

from __future__ import annotations

import re

LONG_SCALE = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-", "BB+", "BB",
              "BB-", "B+", "B", "B-", "C+", "C", "C-", "D"]
SHORT_SCALE = ["A1+", "A1", "A2+", "A2", "A3+", "A3", "A4+", "A4", "D"]
LOWEST_INVESTMENT_GRADE = LONG_SCALE.index("BBB-")

_AGENCY = re.compile(
    r"^(\[?ICRA\]?|CRISIL|CARE|IND|FITCH|BWR|BRICKWORK|ACUITE|ACUITÉ|IVR|INFOMERICS|PR)\s*",
)
_PREFIXES = re.compile(r"^(PP-?MLD|PROVISIONAL|PROV\.?)\s*")
_SHORT = re.compile(r"^(A1|A2|A3|A4)(\+)?(?![0-9A-Z])")
_LONG = re.compile(r"^(AAA|AA|A|BBB|BB|B|C|D)([+-])?(?![0-9A-Z])")
NOT_COOPERATING = re.compile(r"NOT\s+COOPERATING|\bINC\b")


def parse_rating(text: object) -> tuple[str, int] | None:
    """'CRISIL AA-/Stable' -> ('long', 3); '[ICRA]A1+' -> ('short', 0); unknown -> None."""
    if not isinstance(text, str):
        return None
    s = text.upper().strip()
    for _ in range(3):
        s = _AGENCY.sub("", s).strip()
        s = _PREFIXES.sub("", s).strip()
    s = s.replace("−", "-").replace("–", "-")
    # Grades off the scale (a typo such as 'AAA+' or 'D-' in a source) count as unknown.
    for term, scale, pattern in (("short", SHORT_SCALE, _SHORT), ("long", LONG_SCALE, _LONG)):
        m = pattern.match(s)
        if m:
            grade = m.group(1) + (m.group(2) or "")
            return (term, scale.index(grade)) if grade in scale else None
    return None


def is_default(text: object) -> bool:
    parsed = parse_rating(text)
    return parsed is not None and parsed[1] == (len(LONG_SCALE) - 1 if parsed[0] == "long"
                                                else len(SHORT_SCALE) - 1)


def notches_down(old: object, new: object) -> int | None:
    """Positive = downgrade by that many notches; None when the scales differ or don't parse."""
    a, b = parse_rating(old), parse_rating(new)
    if a is None or b is None or a[0] != b[0]:
        return None
    return b[1] - a[1]


def falls_below_investment_grade(old: object, new: object) -> bool:
    a, b = parse_rating(old), parse_rating(new)
    if a is None or b is None or a[0] != "long" or b[0] != "long":
        return False
    return a[1] <= LOWEST_INVESTMENT_GRADE < b[1]
