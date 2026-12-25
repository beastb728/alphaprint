"""IPO calendar with anchor allocations (mainboard and SME, 2022+) -> `ipo_anchor` events and
the `mkt_ipo` calendar table.

Sources
- Every past and current public issue: https://www.nseindia.com/api/public-past-issues
- Issue details (size, dates, anchor portion, document links):
  https://www.nseindia.com/api/ipo-detail?symbol={SYMBOL}&series={EQ|SME}
- Anchor allocation report, the company's letter to the exchanges listing every anchor
  investor: https://nsearchives.nseindia.com/content/ipo/ANCHOR_{SYMBOL}.zip (a PDF inside;
  text PDFs are read with pdfplumber, scanned ones with tesseract OCR when installed).

Anchor lock-in (SEBI ICDR, since April 2022): 50% of anchor shares are locked for 30 days and
the rest for 90 days from the date of allotment. Allotment is taken as two trading days before
listing (T+1 of a T+3 listing; the same gap held under T+6), or issue close + 1 weekday while
the listing date is unknown. lockin_30_end = allotment + 30 days, lockin_90_end = allotment +
90 days.

Investor categories (fpi, mf, insurance, other) come from name rules; the rule that fired is
kept per investor under `category_rule` so they can be audited.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pandas as pd

from alphaprint.core.config import IST
from alphaprint.core.models import Event, EventType
from alphaprint.core.timeutil import at_ist
from alphaprint.engine.market.common import NSE_ARCHIVES, NSE_WWW, clean_text, num, parse_date

SRC_LIST = "nse_ipo_list"
SRC_DETAIL = "nse_ipo_detail"
SRC_ANCHOR = "nse_ipo_anchor"
EVENT_SOURCE = "nse_ipo"
LIST_URL = f"{NSE_WWW}/api/public-past-issues"
START = date(2022, 1, 1)

IPO_SCHEMA = """
CREATE TABLE IF NOT EXISTS mkt_ipo (
    symbol VARCHAR NOT NULL,
    issue_start DATE NOT NULL,
    company VARCHAR,
    board VARCHAR,                -- mainboard or sme
    issue_end DATE,
    listing_date DATE,
    issue_price DOUBLE,
    price_band_high DOUBLE,
    isin VARCHAR,
    issue_size_cr DOUBLE,
    anchor_shares BIGINT,         -- anchor portion stated by the exchange
    anchor_parsed_shares BIGINT,  -- sum over parsed investors
    anchor_investors INTEGER,
    anchor_parse VARCHAR,         -- table, text, ocr, none, no_anchor, scanned_no_ocr
    allotment_date DATE,
    lockin_30_end DATE,
    lockin_90_end DATE,
    updated_at TIMESTAMPTZ,
    PRIMARY KEY (symbol, issue_start)
);
"""


def detail_url(symbol: str, board: str) -> str:
    series = "SME" if board == "sme" else "EQ"
    return f"{NSE_WWW}/api/ipo-detail?symbol={symbol}&series={series}"


def anchor_url(symbol: str) -> str:
    return f"{NSE_ARCHIVES}/content/ipo/ANCHOR_{symbol}.zip"


# -- issue list and details ---------------------------------------------------------------------
def parse_issue_list(raw: bytes) -> list[dict]:
    out = []
    for r in json.loads(raw):
        kind = (r.get("securityType") or "").strip().lower()
        if kind not in ("equity", "sme"):
            continue
        start = parse_date(r.get("ipoStartDate"))
        if start is None:
            continue
        band = re.findall(r"\d+(?:\.\d+)?", (r.get("priceRange") or "").replace(",", ""))
        out.append({
            "symbol": (r.get("symbol") or "").strip().upper(),
            "company": clean_text(r.get("company") or r.get("companyName")),
            "board": "sme" if kind == "sme" else "mainboard",
            "issue_start": start, "issue_end": parse_date(r.get("ipoEndDate")),
            "listing_date": parse_date(r.get("listingDate")),
            "issue_price": num(r.get("issuePrice")),
            "price_band_high": float(band[-1]) if band else None,
        })
    return out


_ANCHOR_SHARES = re.compile(r"anchor\s+(?:investor\s+)?(?:reservation\s+)?portion\s+of\s+"
                            r"(?:up\s+to\s+)?([\d,]+)\s+equity", re.IGNORECASE)


def parse_detail(raw: bytes) -> dict:
    d = json.loads(raw)
    info = {clean_text(i.get("title")): i.get("value")
            for i in (d.get("issueInfo") or {}).get("dataList", []) if i.get("title")}
    link = None
    for title, value in info.items():
        if "anchor allocation" in title.lower():
            m = re.search(r"https?://\S+?\.(?:zip|pdf)", str(value), re.IGNORECASE)
            link = m.group(0) if m else None
    size_text = clean_text(info.get("Issue Size"))
    m = _ANCHOR_SHARES.search(size_text)
    total_offered = None
    for b in d.get("bidDetails") or []:
        if clean_text(b.get("category")).lower() == "total":
            total_offered = num(b.get("noOfSharesOffered"))
    meta = d.get("metaInfo") or {}
    return {
        "anchor_link": re.sub(r"https?://(?:archives\.nseindia\.com|nsearchives\.nseindia\.in)",
                              "https://nsearchives.nseindia.com", link) if link else None,
        "anchor_shares": num(m.group(1)) if m else None,
        "offered_ex_anchor": total_offered,
        "isin": meta.get("isin"),
        "listing_date": parse_date(meta.get("listingDate")),
        "issue_size_text": size_text,
        "face_value": _first_number(clean_text(info.get("Face Value"))),
    }


def _first_number(text: str) -> float | None:
    m = re.search(r"\d+(?:\.\d+)?", text.replace(",", ""))
    return float(m.group(0)) if m else None


# -- anchor PDF parsing -------------------------------------------------------------------------
_ROW = re.compile(r"^\s*(\d{1,3})[.)]?\s+(.+?)\s+([\d,]{3,})\s+(?:([\d.]+)\s*%\s+)?"
                  r"(?:Rs\.?\s*)?([\d,]+(?:\.\d+)?)\s+([\d,]+(?:\.\d+)?)\s*$")


def _clean_name(s: str) -> str:
    return clean_text(s.replace("\n", " ")).strip(" -,.")


def rows_from_tables(tables: list[list[list[str | None]]]) -> list[dict]:
    """pdfplumber tables -> investors. A row qualifies when it has a serial number, a name and
    a share count; the header row (when present) tells which column is which."""
    investors = []
    for table in tables:
        cols = None
        for row in table:
            cells = [(c or "").strip() for c in row]
            low = [c.lower() for c in cells]
            if any("name" in c for c in low) and any("share" in c for c in low):
                name_i = next((i for i, c in enumerate(low) if "name" in c), None)
                shares_i = next((i for i, c in enumerate(low) if "share" in c and "%" not in c
                                 and "portion" not in c), None)
                if name_i is not None and shares_i is not None:
                    cols = {"name": name_i, "shares": shares_i,
                            "category": next((i for i, c in enumerate(low)
                                              if "category" in c or "type" in c), None)}
                continue
            if not cells or not re.fullmatch(r"\d{1,3}\.?", cells[0] or ""):
                continue
            if cols is None:  # continuation tables without a header: Sr, Name, Shares, ...
                name_i, shares_i, cat_i = 1, 2, None
            else:
                name_i, shares_i, cat_i = cols["name"], cols["shares"], cols["category"]
            if max(name_i, shares_i) >= len(cells):
                continue
            shares = num(cells[shares_i])
            name = _clean_name(cells[name_i])
            if not name or shares is None or shares <= 0:
                continue
            investors.append({"name": name, "shares": int(shares),
                              "stated_category": _clean_name(cells[cat_i])
                              if cat_i is not None and cat_i < len(cells) else None})
    return investors


def rows_from_text(text: str) -> list[dict]:
    """Fallback for PDFs without usable tables: 'Sr Name Shares [%] Price Amount' lines.
    Name fragments on lines without numbers are prefixed to the next row."""
    investors, pending = [], []
    for line in text.splitlines():
        m = _ROW.match(line)
        if m:
            name = _clean_name(" ".join([*pending, m.group(2)]))
            pending = []
            shares = num(m.group(3))
            if name and shares:
                investors.append({"name": name, "shares": int(shares), "stated_category": None})
        elif re.fullmatch(r"[A-Z0-9&.,'()/\- ]{3,}", line.strip() or "-") and investors:
            pending.append(line.strip())
            if len(pending) > 3:
                pending = pending[-3:]
        else:
            pending = []
    return investors


_OCR_NUM = re.compile(r"([\d§][\d§,.]{3,})\s+(\d{1,3}[.,]\d{1,2})\s*%")
_OCR_RULES = re.compile(r"[|_\[\]{}—–]+")
_OCR_JUNK = re.compile(r"^[\W\d_]*(\d{1,3}[.)]?\s*\|?)?")


_PCT = re.compile(r"(\d{1,3}[.,]\d{1,2})\s*%")
_BIGNUM = re.compile(r"\d[\d§,.]{3,}\d")


def _price_pattern(price: float) -> re.Pattern:
    whole = round(price)
    variants = {str(whole), f"{whole:,}"}
    alt = "|".join(re.escape(v) for v in sorted(variants, key=len, reverse=True))
    frac = "" if abs(price - whole) < 1e-9 else re.escape(f"{price:.2f}".split(".")[1])
    tail = rf"\.{frac}" if frac else r"(?:\.0{1,2})?"
    return re.compile(rf"(?<![\d,.])(?:{alt}){tail}(?![\d,])")


def rows_from_price_lines(text: str, anchor_total: float, price: float) -> list[dict]:
    """Rows without a readable '%' column: anchor letters print the bid price in every row, so
    a line holding the price takes its share count from the last number before the price
    that fits inside the anchor book."""
    pat = _price_pattern(price)
    investors, fragments = [], []
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", _OCR_RULES.sub(" ", raw)).strip()
        if re.search(r"\bTOTAL\b", line, re.IGNORECASE):
            fragments = []
            continue
        pm = pat.search(line)
        cands = [(c, num(re.sub(r"\D", "", c.group(0)))) for c in _BIGNUM.finditer(
            line[:pm.start()]) if not re.fullmatch(r"\d+\.\d{1,2}", c.group(0))] if pm else []
        cands = [(c, v) for c, v in cands if v and 100 <= v <= anchor_total * 1.001]
        if not cands:
            cleaned = _OCR_JUNK.sub("", line).strip(" |_-*.")
            if len(re.sub(r"[^A-Za-z]", "", cleaned)) >= 3:
                fragments = [*fragments, cleaned][-3:]
            continue
        c, shares = cands[-1]
        core = _OCR_JUNK.sub("", line[:c.start()]).strip(" |_-*.")
        name = _clean_name(" ".join([core, *fragments]) if core else " ".join(fragments))
        fragments = []
        if name:
            investors.append({"name": name, "shares": int(shares), "stated_category": None})
    return investors


def rows_from_ocr(text: str, anchor_total: float | None = None) -> list[dict]:
    """OCR output (or a noisy OCR text layer) of an anchor table. Each row is anchored on its
    'shares pct%' line; the name is the text before the numbers plus the fragment lines just
    above it (cells are vertically centred, so wrapped names straddle the number line).

    With the stated anchor total, the share count is the number on the line closest to
    pct x total (OCR often reads the amount column instead), else pct x total itself
    (`shares_from_pct`). Names are approximate; shares are what category shares need."""
    investors, fragments = [], []
    for raw in text.splitlines():
        line = re.sub(r"\s+", " ", _OCR_RULES.sub(" ", raw)).strip()
        if re.search(r"\bTOTAL\b", line, re.IGNORECASE):
            fragments = []
            continue
        m = _OCR_NUM.search(line)
        pm = _PCT.search(line) if anchor_total else None
        if not m and not (pm and _BIGNUM.search(line[:pm.start()])):
            cleaned = _OCR_JUNK.sub("", line).strip(" |_-*.")
            if len(re.sub(r"[^A-Za-z]", "", cleaned)) >= 3:
                fragments.append(cleaned)
                fragments = fragments[-3:]
            elif not cleaned:
                fragments = fragments[-3:]
            continue
        from_pct = False
        if anchor_total and pm:
            pct = float(pm.group(1).replace(",", "."))
            expected = pct / 100 * anchor_total
            cands = [num(re.sub(r"\D", "", c.replace("§", "5"))) for c in _BIGNUM.findall(line)]
            cands = [c for c in cands if c]
            best = min(cands, key=lambda c: abs(c - expected), default=None)
            if best is not None and expected and abs(best - expected) <= 0.03 * expected + 2:
                shares = best
            else:
                shares, from_pct = round(expected), True
            cut = _BIGNUM.search(line)
            core = line[:cut.start()] if cut else line[:pm.start()]
        else:
            shares = num(re.sub(r"\D", "", m.group(1).replace("§", "5")))
            core = line[:m.start()]
        core = _OCR_JUNK.sub("", core).strip(" |_-*.")
        name = _clean_name(" ".join([core, *fragments]) if core else " ".join(fragments))
        fragments = []
        if shares and shares >= 100 and name:
            row = {"name": name, "shares": int(shares), "stated_category": None}
            if from_pct:
                row["shares_from_pct"] = True
            investors.append(row)
    return investors


def _best_loose(text: str, anchor_total: float | None, price: float | None) -> list[dict]:
    """The loose parse ('%'-anchored or price-anchored) whose total lands closest to the
    stated anchor book without overshooting it by more than 5%."""
    options = [rows_from_ocr(text, anchor_total)]
    if anchor_total and price:
        options.append(rows_from_price_lines(text, anchor_total, price))

    def score(rows: list[dict]) -> float:
        rows, status = check_rows(rows, anchor_total)
        total = sum(r["shares"] for r in rows)
        if not anchor_total:
            return total
        return -abs(1 - total / anchor_total) if status != "over" else -10.0

    return max(options, key=score)


def check_rows(investors: list[dict], anchor_total: float | None
               ) -> tuple[list[dict], str]:
    """Drop exact repeats (letters often repeat the mutual-fund rows in a scheme-wise table)
    and rows larger than the whole anchor book. If the total still overshoots the stated
    anchor book by more than 5%, keep the leading rows whose running total lands closest to
    it (the full list comes first; repeated tables follow). -> (rows, status) with status
    'ok', 'truncated' or 'over'."""
    seen, out = set(), []
    for inv in investors:
        key = (re.sub(r"[^A-Z0-9]", "", inv["name"].upper()), inv["shares"])
        if key in seen:
            continue
        seen.add(key)
        if anchor_total and inv["shares"] > anchor_total * 1.001:
            continue
        out.append(inv)
    total = sum(i["shares"] for i in out)
    if not anchor_total or total <= anchor_total * 1.05:
        return out, "ok"
    running, best_n, best_gap = 0, 0, float("inf")
    for n, inv in enumerate(out, 1):
        running += inv["shares"]
        gap = abs(running - anchor_total)
        if running <= anchor_total * 1.02 and gap < best_gap:
            best_n, best_gap = n, gap
    if best_n and best_gap <= anchor_total * 0.25:
        return out[:best_n], "truncated"
    return out, "over"


def _suffix(method: str, status: str) -> str:
    return method if status == "ok" else f"{method}_{'truncated' if status == 'truncated' else 'unchecked'}"


def ocr_cache_path(pdf_bytes: bytes) -> Path:
    import hashlib

    from alphaprint.core import config

    return config.DATA_DIR / "derived" / "ocr" / f"{hashlib.sha256(pdf_bytes).hexdigest()}.txt"


def ocr_pdf(pdf_bytes: bytes, dpi: int = 250, workers: int = 6, cache: bool = True) -> str:
    """Render each page with pypdfium2 and OCR it with tesseract (if installed), several pages
    at a time (tesseract is single-threaded). The text is cached by the PDF's sha256 under
    data/derived/ocr/, so re-parses do not OCR again."""
    from concurrent.futures import ThreadPoolExecutor

    cached = ocr_cache_path(pdf_bytes) if cache else None
    if cached is not None and cached.exists():
        return cached.read_text()
    exe = shutil.which("tesseract")
    if not exe:
        return ""
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(pdf_bytes)
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for i in range(len(pdf)):
            p = Path(tmp) / f"p{i}.png"
            pdf[i].render(scale=dpi / 72).to_pil().save(p)
            paths.append(p)

        def run(p: Path) -> str:
            out = subprocess.run([exe, str(p), "stdout", "--psm", "6"], capture_output=True,
                                 text=True, timeout=300, check=False,
                                 env={**os.environ, "OMP_THREAD_LIMIT": "1"})
            return out.stdout

        with ThreadPoolExecutor(max_workers=workers) as pool:
            texts = list(pool.map(run, paths))
    text = "\n".join(texts)
    if cached is not None:
        cached.parent.mkdir(parents=True, exist_ok=True)
        cached.write_text(text)
    return text


def parse_anchor_pdf(pdf_bytes: bytes, allow_ocr: bool = True,
                     anchor_total: float | None = None,
                     price: float | None = None) -> tuple[list[dict], str]:
    """-> (investors, method) with method in table, text, text_loose, ocr, none,
    scanned_no_ocr. With a stated anchor total every candidate parse is scored by how close
    its checked total lands to it; without one the first non-empty parse in that order wins."""
    import pdfplumber

    tables, text = [], []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages:
            tables += page.extract_tables() or []
            text.append(page.extract_text() or "")
    joined = "\n".join(text)
    scanned = len(joined.strip()) < 50
    candidates: list[tuple[str, list[dict]]] = []
    if not scanned:
        candidates += [("table", rows_from_tables(tables)), ("text", rows_from_text(joined)),
                       ("text_loose", _best_loose(joined, anchor_total, price))]
    elif allow_ocr and shutil.which("tesseract"):
        ocr_text = ocr_pdf(pdf_bytes)
        candidates += [("ocr", _best_loose(ocr_text, anchor_total, price)),
                       ("ocr", rows_from_text(ocr_text))]
    else:
        return [], "scanned_no_ocr"
    candidates = [(m, rows) for m, rows in candidates if rows]
    if not candidates:
        return [], "none"
    if not anchor_total:
        return candidates[0][1], candidates[0][0]

    def score(item: tuple[str, list[dict]]) -> float:
        rows, status = check_rows(item[1], anchor_total)
        total = sum(r["shares"] for r in rows)
        return -abs(1 - total / anchor_total) - (10.0 if status == "over" else 0.0)

    method, rows = max(candidates, key=score)
    return rows, method


def parse_anchor_zip(content: bytes, allow_ocr: bool = True, anchor_total: float | None = None,
                     price: float | None = None) -> tuple[list[dict], str, datetime | None]:
    """-> (investors, method, newest file time in the zip as IST). Rows are checked against
    the stated anchor total; a parse that still overshoots it gets '_unchecked' appended."""
    if content[:4] == b"%PDF":
        inv, method = parse_anchor_pdf(content, allow_ocr, anchor_total, price)
        inv, status = check_rows(inv, anchor_total)
        return inv, _suffix(method, status), None
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        infos = [i for i in zf.infolist() if i.filename.lower().endswith(".pdf")]
        newest = max((datetime(*i.date_time, tzinfo=IST) for i in infos), default=None)
        investors, methods = [], []
        for i in infos:
            inv, method = parse_anchor_pdf(zf.read(i), allow_ocr, anchor_total, price)
            investors += inv
            methods.append(method)
    best = next((m for m in ("table", "text", "text_loose", "ocr") if m in methods),
                methods[0] if methods else "none")
    investors, status = check_rows(investors, anchor_total)
    return investors, _suffix(best, status), newest


# -- investor categories ------------------------------------------------------------------------
INDIAN_AMCS = (
    "360 ONE", "ADITYA BIRLA SUN LIFE", "AXIS", "BAJAJ FINSERV", "BANDHAN", "BARODA BNP",
    "CANARA ROBECO", "DSP", "EDELWEISS", "FRANKLIN INDIA", "FRANKLIN TEMPLETON", "GROWW",
    "HDFC", "HELIOS", "HSBC", "ICICI PRUDENTIAL", "IDBI", "IDFC", "INVESCO INDIA", "ITI",
    "JM FINANCIAL", "KOTAK", "LIC MUTUAL", "MAHINDRA MANULIFE", "MIRAE ASSET", "MOTILAL OSWAL",
    "NAVI", "NIPPON", "NJ ", "OLD BRIDGE", "PGIM INDIA", "PPFAS", "PARAG PARIKH", "QUANT",
    "QUANTUM", "SAMCO", "SBI", "SHRIRAM", "SUNDARAM", "TATA", "TAURUS", "TRUST MUTUAL",
    "UNION", "UTI", "WHITEOAK", "ZERODHA", "UNIFI", "ANGEL ONE", "JIOBLACKROCK",
)
_INSURANCE = re.compile(r"INSURANCE\s+(COMPANY|CORPORATION|CO\b|LTD|LIMITED)|LIFE INSURANCE|"
                        r"GENERAL INSURANCE|REINSURANCE|ASSURANCE", re.IGNORECASE)
_MF = re.compile(r"MUTUAL FUND|\bMF\b|TRUSTEE|ASSET MANAGEMENT|\bAMC\b", re.IGNORECASE)
_FPI = re.compile(
    r"\b(PLC|LLC|L\.?L\.?C|INC|L\.?P\.?|LP|SICAV|ICAV|OEIC|UCITS|VCC|PCC|PTE|GMBH|S\.?A\.?|"
    r"N\.?V\.?|AG|B\.?V\.?|SPC|SP)\b|MAURITIUS|SINGAPORE|CAYMAN|LUXEMBOURG|IRELAND|"
    r"MONETARY AUTHORITY|GOVERNMENT OF|ABU DHABI|KUWAIT|NORGES|QATAR|SAUDI|BLACKROCK|VANGUARD|"
    r"FIDELITY|GOLDMAN|MORGAN STANLEY|NOMURA|SOCIETE GENERALE|BNP PARIBAS ARBITRAGE|"
    r"CITIGROUP|JPMORGAN|J\.P\. MORGAN|BARCLAYS|UBS|MERRILL|GOVERNMENT PENSION|"
    r"PENSION PLAN|RETIREMENT|EMPLOYEES RETIREMENT|TEACHERS|MASTER FUND|OPPORTUNITIES FUND LTD|"
    r"\bFUND,? (LTD|LIMITED)\b|INVESTMENT AUTHORITY|SOVEREIGN|EASTSPRING|ABERDEEN|ASHMORE|"
    r"BAILLIE GIFFORD|NEUBERGER|ALLIANZ GLOBAL|COPTHALL|AMERICAN FUNDS|CAPITAL GROUP|"
    r"MANULIFE GLOBAL|EMPLOYEE BENEFIT|COMMINGLED|\bFIAM\b|\bTRUST FOR\b|SUPERANNUATION|"
    r"ENDOWMENT|UNIVERSITY|FOUNDATION|STICHTING|KAPITALVERWALTUNG|GESELLSCHAFT|\bMBH\b|"
    r"AUSTRALIANSUPER|\bODI\b|BNP PARIBAS|GROUP TRUST|SHARE TRUST|WHOLESALE GLOBAL|"
    r"\bFCP\b|\bSICAV\b|INVESTMENT TRUST PLC|\bASIA\b.*\bFUND\b", re.IGNORECASE)
_AIF = re.compile(r"\bAIF\b|ALTERNATIVE INVESTMENT|CATEGORY\s*(II|III|2|3)|\bCAT\s*(II|III)\b",
                  re.IGNORECASE)


def categorise(name: str, stated: str | None = None) -> tuple[str, str]:
    """-> (category, rule). Stated categories in the document win."""
    if stated:
        s = stated.lower()
        if "fpi" in s or "foreign" in s or "fii" in s:
            return "fpi", "stated"
        if "mutual" in s or s.strip() in ("mf",):
            return "mf", "stated"
        if "insurance" in s or s.strip() in ("ic",):
            return "insurance", "stated"
        if s.strip():
            return "other", "stated"
    n = clean_text(name).upper()
    if _INSURANCE.search(n) and not _MF.search(n):
        return "insurance", "insurance_words"
    if _AIF.search(n):
        return "other", "aif"
    if _MF.search(n):
        return "mf", "mf_words"
    if any(n.startswith(a) for a in INDIAN_AMCS) and re.search(
            r"\bFUND\b|SCHEME|PLAN|HYBRID|\bDEBT\b|EQUITY|FLEXI|\bCAP\b|OPPORTUNIT|ADVANTAGE|"
            r"\bELSS\b|TAX SAVER|BALANCED|MULTI|SMALL|MIDCAP|MID CAP|LARGE|VALUE|FOCUSED|"
            r"BLUECHIP|BLUE CHIP|\bMNC\b|INFRA|CONSUMPTION|MANUFACTURING|ARBITRAGE", n) and not \
            re.search(r"\b(PVT|PRIVATE|BANK)\b", n):
        return "mf", "indian_amc_scheme"
    if _FPI.search(n):
        return "fpi", "foreign_markers"
    if re.search(r"\bFUND\b", n) and not re.search(r"PRIVATE LIMITED|PVT|\bLLP\b", n):
        return "fpi", "fund_not_indian_company"
    return "other", "default"


# -- dates, events ------------------------------------------------------------------------------
def weekdays_back(d: date, n: int) -> date:
    while n > 0:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def weekdays_forward(d: date, n: int) -> date:
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def lockin_dates(listing: date | None, issue_end: date | None) -> tuple[date | None, ...]:
    if listing is not None:
        allot = weekdays_back(listing, 2)
    elif issue_end is not None:
        allot = weekdays_forward(issue_end, 1)
    else:
        return None, None, None
    return allot, allot + timedelta(days=30), allot + timedelta(days=90)


def build_event(issue: dict, detail: dict, investors: list[dict], method: str,
                newest: datetime | None, fetched_at: datetime) -> Event | None:
    if not investors and method == "no_anchor":
        return None
    listing = issue.get("listing_date") or detail.get("listing_date")
    allot, l30, l90 = lockin_dates(listing, issue.get("issue_end"))
    price = issue.get("issue_price") or issue.get("price_band_high")
    anchors = []
    for inv in investors:
        cat, rule = categorise(inv["name"], inv.get("stated_category"))
        anchors.append({"name": inv["name"], "category": cat, "shares": inv["shares"],
                        "category_rule": rule})
    parsed = sum(a["shares"] for a in anchors)
    anchor_total = detail.get("anchor_shares") or (parsed or None)
    size_cr = None
    if price and detail.get("offered_ex_anchor"):
        size_cr = (detail["offered_ex_anchor"] + (anchor_total or 0)) * price / 1e7

    def share(cat: str) -> float | None:
        return sum(a["shares"] for a in anchors if a["category"] == cat) / parsed if parsed \
            else None

    if newest is not None and issue["issue_start"] - timedelta(days=5) <= newest.date() <= \
            issue["issue_start"]:
        public, estimated = newest + timedelta(minutes=30), True
    else:
        public, estimated = at_ist(weekdays_back(issue["issue_start"], 1), time(21, 0)), True
    payload = {
        "issue_size_cr": round(size_cr, 2) if size_cr else None,
        "anchor_investors": anchors,
        "listing_date": listing.isoformat() if listing else None,
        "lockin_30_end": l30.isoformat() if l30 else None,
        "lockin_90_end": l90.isoformat() if l90 else None,
        "allotment_date": allot.isoformat() if allot else None,
        "allotment_estimated": True,
        "company": issue["company"], "board": issue["board"],
        "issue_start": issue["issue_start"].isoformat(),
        "issue_end": issue["issue_end"].isoformat() if issue.get("issue_end") else None,
        "issue_price": price,
        "anchor_shares": anchor_total, "anchor_parsed_shares": parsed,
        "anchor_amount_cr": round(anchor_total * price / 1e7, 2) if anchor_total and price
        else None,
        "parse_coverage": round(parsed / anchor_total, 3) if parsed and anchor_total else None,
        "parse_method": method,
        "fpi_share": share("fpi"), "mf_share": share("mf"), "insurance_share": share("insurance"),
        "doc_url": detail.get("anchor_link"),
    }
    return Event(
        source=EVENT_SOURCE, event_type=EventType.IPO_ANCHOR,
        natural_key=f"{issue['symbol']}|{issue['issue_start']:%Y-%m-%d}",
        event_date=weekdays_back(issue["issue_start"], 1), first_public_at=public,
        fetched_at=fetched_at, payload=payload, isin=detail.get("isin"),
        symbol=issue["symbol"], exchange="NSE", source_url=detail.get("anchor_link"),
        pit_estimated=estimated)


def _calendar_row(issue: dict, detail: dict, ev: Event | None, method: str) -> dict:
    p = ev.payload if ev else {}
    listing = issue.get("listing_date") or detail.get("listing_date")
    allot, l30, l90 = lockin_dates(listing, issue.get("issue_end"))
    return {
        "symbol": issue["symbol"], "issue_start": issue["issue_start"],
        "company": issue["company"], "board": issue["board"], "issue_end": issue["issue_end"],
        "listing_date": listing, "issue_price": issue.get("issue_price"),
        "price_band_high": issue.get("price_band_high"), "isin": detail.get("isin"),
        "issue_size_cr": p.get("issue_size_cr"), "anchor_shares": detail.get("anchor_shares"),
        "anchor_parsed_shares": p.get("anchor_parsed_shares"),
        "anchor_investors": len(p.get("anchor_investors", [])) if p else 0,
        "anchor_parse": method, "allotment_date": allot, "lockin_30_end": l30,
        "lockin_90_end": l90,
    }


def collect_range(start: date, end: date, store_path=None, offline: bool = False,
                  force: bool = False, fetcher=None, allow_ocr: bool = False,
                  progress=print, only: set[str] | None = None) -> dict[str, int]:
    from alphaprint.core.http import Fetcher
    from alphaprint.core.timeutil import now_ist
    from alphaprint.engine.market.common import (
        PARSE_ERRORS,
        RawCache,
        done_keys,
        fetch_raw,
        open_store,
        write_log,
    )

    today = now_ist().date()
    fetcher = None if offline else (fetcher or Fetcher())
    list_cache = RawCache(SRC_LIST)
    log: list[dict] = []
    if offline:
        keys = sorted(list_cache.all())
        if not keys:
            return {"issues": 0}
        res = fetch_raw(None, SRC_LIST, keys[-1], LIST_URL, "json", list_cache, log)
    else:
        res = fetch_raw(fetcher, SRC_LIST, f"past_issues_{today:%Y-%m-%d}", LIST_URL, "json",
                        list_cache, log)
    issues = [i for i in parse_issue_list(res.content or b"[]")
              if max(start, START) <= i["issue_start"] <= end + timedelta(days=30)]
    with open_store(store_path) as s:
        s.con.execute(IPO_SCHEMA)
        write_log(s, log)
        done_detail = done_keys(s, SRC_DETAIL)
    stats = {"issues": len(issues), "events": 0, "with_anchor_doc": 0, "parsed": 0,
             "scanned_no_ocr": 0, "errors": 0}
    det_cache, anc_cache = RawCache(SRC_DETAIL), RawCache(SRC_ANCHOR)
    for issue in sorted(issues, key=lambda i: i["issue_start"]):
        sym = issue["symbol"]
        key = f"{sym}_{issue['issue_start']:%Y%m%d}"
        if only is not None and key not in only:
            continue
        settled = issue["listing_date"] is not None and issue["listing_date"] < today - \
            timedelta(days=7)
        if offline and det_cache.get(key) is None:
            continue
        if key in done_detail and settled and not force and not offline:
            continue
        log = []
        dres = fetch_raw(fetcher, SRC_DETAIL, key, detail_url(sym, issue["board"]), "json",
                         det_cache, log, refresh=not settled and not offline)
        try:
            detail = parse_detail(dres.content) if dres.content else {}
        except PARSE_ERRORS as exc:
            progress(f"{key}: detail {exc!r}")
            detail = {}
        investors, method, newest = [], "no_anchor", None
        if detail.get("anchor_link") and offline and anc_cache.get(key) is None:
            method = "missing"
        elif detail.get("anchor_link"):
            stats["with_anchor_doc"] += 1
            ares = fetch_raw(fetcher, SRC_ANCHOR, key, detail["anchor_link"],
                             detail["anchor_link"].rsplit(".", 1)[-1].lower(), anc_cache, log)
            if ares.content:
                try:
                    investors, method, newest = parse_anchor_zip(
                        ares.content, allow_ocr, detail.get("anchor_shares"),
                        issue.get("issue_price") or issue.get("price_band_high"))
                except (*PARSE_ERRORS, zipfile.BadZipFile, RuntimeError) as exc:
                    stats["errors"] += 1
                    method = "error"
                    progress(f"{key}: anchor {exc!r}")
            else:
                method = "missing"
        stats["parsed"] += bool(investors)
        stats["scanned_no_ocr"] += method == "scanned_no_ocr"
        ev = build_event(issue, detail, investors, method, newest,
                         dres.fetched_at or now_ist())
        with open_store(store_path) as s:
            s.con.execute(IPO_SCHEMA)
            if ev is not None:
                stats["events"] += s.upsert_events([ev])
            row = _calendar_row(issue, detail, ev, method)
            row["updated_at"] = now_ist()
            s.con.register("_ipo", pd.DataFrame([row]))
            s.con.execute("INSERT OR REPLACE INTO mkt_ipo BY NAME SELECT * FROM _ipo")
            s.con.unregister("_ipo")
            write_log(s, log)
        if progress and (stats["issues"] < 50 or stats["parsed"] % 25 == 1):
            progress(f"{key}: {issue['board']} anchors={len(investors)} via {method}")
    return stats


def ocr_pending(start: date, end: date, store_path=None) -> dict[str, int]:
    """Offline pass: OCR the anchor reports that the network pass left as scanned images."""
    from alphaprint.engine.market.common import open_store

    with open_store(store_path) as s:
        s.con.execute(IPO_SCHEMA)
        keys = {f"{sym}_{d:%Y%m%d}" for sym, d in s.con.execute(
            "SELECT symbol, issue_start FROM mkt_ipo WHERE (anchor_parse LIKE 'scanned_no_ocr%' "
            "OR anchor_parse LIKE 'ocr%' OR anchor_parse LIKE 'none%') "
            "AND issue_start BETWEEN ? AND ?", [start, end]).fetchall()}
    if not keys:
        return {"pending": 0}
    stats = collect_range(start, end, store_path=store_path, offline=True, force=True,
                          allow_ocr=True, only=keys)
    stats["pending"] = len(keys)
    return stats

