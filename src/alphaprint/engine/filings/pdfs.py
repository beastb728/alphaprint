"""BSE announcement attachments, parsed with pdfplumber only where the announcement text is not
enough. Four purposes, in priority order:

- `pref`      preferential-allotment events: allottee names tagged promoter / non_promoter,
              shares and price.
- `auditor`   auditor resignations whose text does not name the firm.
- `rating`    'Credit Rating' notices whose text gives no action or no rating.
- `candidate` allotment, issue-of-securities, EGM / postal-ballot and fund-raising board
              outcomes whose text does not mention a preferential issue: the PDF decides.

Results are cached in `fil_pdf` keyed by (BSE NEWSID, purpose); `bse.announcement_events`
folds them in, so re-parsing announcements never loses them.

Disk: attachments average ~1.2 MB and EGM notices run to 10+ MB, so a PDF is kept with save_raw
(`bse_pdf`) only when it is a preferential filing or yields a result; otherwise its extracted
text is kept, gzipped (`bse_pdf_text`), which is enough to re-run the text rules. Non-preferential
attachments larger than MAX_BYTES (from BSE's Fld_Attachsize) are skipped and recorded as such.
"""

from __future__ import annotations

import gzip
import io
import json
import re
from typing import Any

from alphaprint.core.http import Fetcher, FetchError
from alphaprint.core.raw import save_raw
from alphaprint.core.timeutil import now_ist
from alphaprint.engine.filings import classify
from alphaprint.engine.filings.common import (
    BSE_REFERER,
    LockedStore,
    clean,
    find_raw,
    log,
    num,
    request,
)

SRC_PDF = "bse_pdf"
SRC_PDF_TEXT = "bse_pdf_text"
MAX_PAGES = 15
MAX_BYTES = 8_000_000  # skip non-preferential attachments BSE lists as larger than this
MAX_PARSE_BYTES = 30_000_000  # never parse a download larger than this (any purpose)
PURPOSES = ("pref", "auditor", "rating", "candidate")

DDL = """
CREATE TABLE IF NOT EXISTS fil_pdf (
    news_id VARCHAR NOT NULL,
    purpose VARCHAR NOT NULL,     -- pref | auditor | rating | candidate
    status VARCHAR NOT NULL,      -- ok | none | error | skipped
    result JSON,
    raw_path VARCHAR,
    parsed_at TIMESTAMPTZ,
    error VARCHAR,
    PRIMARY KEY (news_id, purpose)
);
"""


def ensure_tables(store: LockedStore) -> None:
    store.execute(DDL)


# -- text extraction ------------------------------------------------------------------------

def pdf_text_tables(pdf_bytes: bytes, max_pages: int = MAX_PAGES) -> tuple[str, list]:
    import pdfplumber

    tables: list = []
    texts: list[str] = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages[:max_pages]:
            try:
                tables.extend(page.extract_tables() or [])
            except Exception as exc:  # noqa: BLE001 - pdfminer raises many types on bad pages
                log.debug("table extraction failed on a page: %s", exc)
            texts.append(page.extract_text() or "")
            # pdfplumber caches every page's objects until the document closes: a 27 MB filing
            # peaked at ~2.2 GB without this, ~0.3 GB with it.
            page.close()
    return "\n".join(texts), tables


# -- allottees ------------------------------------------------------------------------------

_NONPROM = r"non\s*[-–]?\s*promoters?"
_NONPROM_RE = re.compile(_NONPROM, re.IGNORECASE)
_PROMOTER = re.compile(r"\bpromoters?\b", re.IGNORECASE)
_NON_PROMOTER = re.compile(
    _NONPROM + r"|\bpublic\b|\bfpi\b|\bfii\b|foreign\s+portfolio|\baif\b"
    r"|alternat(?:e|ive)\s+investment|mutual\s+fund|body\s+corporate|individual|\bhuf\b|\bnri\b"
    r"|qualified\s+institutional", re.IGNORECASE)
_NAME_HDR = re.compile(r"name|allottee|investor|subscriber", re.IGNORECASE)
_CAT_HDR = re.compile(r"categor|status|promoter", re.IGNORECASE)
_QTY_HDR = re.compile(r"no\.?\s*of|number\s+of|shares|warrants|quantity", re.IGNORECASE)
_JUNK_NAME = re.compile(
    r"^(total|grand\s+total|sr\.?|s\.?\s*no\.?|name.*|nil|-+|\d+[.)]?|particulars|na|n\.a\.)$",
    re.IGNORECASE)
_HONORIFIC = re.compile(r"^(m/?s\.?|mr\.?|ms\.?|mrs\.?|shri|smt\.?|dr\.?)\s+", re.IGNORECASE)
# Words that mark a table label or sentence fragment rather than an allottee's name.
_NOT_A_NAME = re.compile(
    r"\b(allot\w*|price|outcome|securities|issue[ds]?|investors?|details|number|total|"
    r"consideration|conversion|particulars|resolution|poll|votes?|category|subscription|"
    r"approval|regulation|shareholding|paid[- ]?up|issued|pre|post|type|nature|description|"
    r"percentage|applicable|warrants?\s+on|equity\s+shares\s+on|exercise|remarks?)\b",
    re.IGNORECASE)


def _is_name(name: str) -> bool:
    return (3 <= len(name) <= 120 and not _JUNK_NAME.match(name)
            and not _NOT_A_NAME.search(name) and not re.search(r"\d{3,}", name)
            and bool(re.search(r"[A-Za-z]{2,}", name)))


def category_of(text: str | None) -> str | None:
    if not text:
        return None
    if _NONPROM_RE.search(text):
        return "non_promoter"
    if _PROMOTER.search(text):
        return "promoter"
    if _NON_PROMOTER.search(text):
        return "non_promoter"
    return None


def _cell(v: Any) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()


def _clean_name(name: str) -> str:
    return _HONORIFIC.sub("", name.strip(" .,:;-")).strip()


def allottees_from_tables(tables: list[list[list[Any]]]) -> list[dict]:
    """Rows of tables whose header names the allottees; category from a category column when
    there is one, otherwise left None for text inference."""
    out: list[dict] = []
    for table in tables:
        if not table or len(table) < 2:
            continue
        hdr_idx = name_col = cat_col = qty_col = None
        for i, row in enumerate(table[:4]):
            cells = [_cell(c) for c in row]
            n = next((j for j, c in enumerate(cells)
                      if _NAME_HDR.search(c) and not re.search(r"\bpan\b|address", c,
                                                               re.IGNORECASE)), None)
            if n is None:
                continue
            hdr_idx, name_col = i, n
            cat_col = next((j for j, c in enumerate(cells) if j != n and _CAT_HDR.search(c)), None)
            qty_col = next((j for j, x in enumerate(cells)
                            if j not in (n, cat_col) and _QTY_HDR.search(x)), None)
            break
        if hdr_idx is None or name_col is None:
            continue
        hdr = [_cell(c) for c in table[hdr_idx]]
        if len(hdr[name_col]) > 60 or sum(1 for c in hdr if c) < 2:
            continue  # a 'Particulars | Details' key-value table, not a list of allottees
        section: str | None = None  # 'Promoter Group' / 'Non-Promoter' section rows
        for row in table[hdr_idx + 1:]:
            cells = [_cell(c) for c in row]
            filled = [c for c in cells if c]
            if len(filled) == 1 and category_of(filled[0]) and len(filled[0]) < 60:
                section = category_of(filled[0])
                continue
            if name_col >= len(cells):
                continue
            name = _clean_name(cells[name_col])
            if not _is_name(name):
                continue
            item: dict[str, Any] = {"name": name, "category": None}
            if cat_col is not None and cat_col < len(cells):
                item["category"] = category_of(cells[cat_col])
            if item["category"] is None:
                others = " ".join(c for j, c in enumerate(cells) if j != name_col)
                item["category"] = category_of(others) if _PROMOTER.search(others) or \
                    _NONPROM_RE.search(others) else section
            if qty_col is not None and qty_col < len(cells):
                q = re.sub(r"[^\d.]", "", cells[qty_col])
                if q.replace(".", "", 1).isdigit():
                    item["shares"] = float(q)
            out.append(item)
    return out


_LINE = re.compile(
    r"^\s*(?:\d{1,3}[.)]?\s+)?(?:M/?s\.?\s*)?([A-Z][A-Za-z0-9.&'(),\- ]{2,90}?)\s+"
    r"(Promoter(?:\s*(?:&|and)?\s*Promoter)?(?:\s*Group)?|Non\s*[-–]?\s*Promoter[A-Za-z \-]*|Public)\b",
    re.MULTILINE)
_NAMED = re.compile(
    r"name\s+of\s+(?:the\s+)?(?:proposed\s+)?(?:allottee|investor|subscriber)s?\s+(?:is|are|:)"
    r"\s*[:\-]?\s*[‘'\"“]?([^’'\"”\n;]{3,120}?)\s*[’'\"”.;]", re.IGNORECASE)
_ALLOTTED_TO = re.compile(
    r"allot(?:ted|ment)\b[^.]{0,200}?\bto\s+(?:M/?s\.?\s*)?"
    r"([A-Z][A-Za-z0-9&.,'\- ]{2,80}?(?:Limited|Ltd\.?|LLP|Trust|Fund))", re.DOTALL)


def allottees_from_text(text: str) -> list[dict]:
    out = []
    for m in _LINE.finditer(text):
        name = _clean_name(m.group(1))
        if _is_name(name):
            out.append({"name": name, "category": category_of(m.group(2))})
    flat = re.sub(r"\s+", " ", text)
    for pat in (_NAMED, _ALLOTTED_TO):
        for m in pat.finditer(flat):
            name = _clean_name(m.group(1))
            if _is_name(name) and len(name) >= 4:
                out.append({"name": name, "category": None})
    return out


def infer_categories(items: list[dict], text: str) -> list[dict]:
    """Fill missing categories from the text around each name ('X, a member of the promoter
    group' -> promoter). Without such a mention an allottee is non_promoter, flagged as
    inferred."""
    flat = re.sub(r"\s+", " ", text)
    low = flat.lower()
    out = []
    for it in items:
        it = dict(it)
        if it.get("category") is None:
            key = it["name"].lower()[:14]
            cat = None
            for m in re.finditer(re.escape(key), low):
                # Tight window: '<name> ("X"), a member of the promoter group' style mentions.
                window = flat[max(0, m.start() - 40): m.end() + 110]
                if _PROMOTER.search(window):
                    cat = category_of(window)
                if cat:
                    break
            it["category"] = cat or "non_promoter"
            it["category_inferred"] = True
        out.append(it)
    return out


def _dedupe(items: list[dict]) -> list[dict]:
    seen: dict[str, dict] = {}
    for it in items:
        key = re.sub(r"[^a-z0-9]", "", it["name"].lower())
        if not key:
            continue
        prev = seen.get(key)
        if prev is None:
            seen[key] = dict(it)
        else:
            for k, v in it.items():
                if prev.get(k) is None and v is not None:
                    prev[k] = v
    return list(seen.values())


def extract_allottees(text: str, tables: list) -> dict[str, Any]:
    items = allottees_from_tables(tables)
    source = "pdf_table"
    if not items:
        items = allottees_from_text(text)
        source = "pdf_text" if items else "pdf_none"
    items = infer_categories(_dedupe(items), text)
    shares, price = classify.extract_shares_price(re.sub(r"\s+", " ", text))
    return {"allottees": items, "source": source, "shares": shares, "price": price}


# -- per-purpose parsing --------------------------------------------------------------------

def parse_candidate(text: str, tables: list, ann: dict) -> dict[str, Any]:
    head = re.sub(r"\s+", " ", text[:6000])
    if not classify.is_preferential(head):
        return {"is_pref": False}
    info = classify.classify_preferential(ann.get("category"), ann.get("subcategory"),
                                          ann.get("subject"), head)
    if info is None or info.stage is None:
        return {"is_pref": False, "note": info.note if info else "no_stage"}
    result = extract_allottees(text, tables) if info.stage != "shareholder_approval" else \
        {"allottees": [], "source": "pdf_none", "shares": info.shares, "price": info.price}
    result.update({"is_pref": True, "stage": info.stage, "instrument": info.instrument})
    if result.get("shares") is None:
        result["shares"] = info.shares
    if result.get("price") is None:
        result["price"] = info.price
    return result


_FIRM = re.compile(
    r"M/?s\.?\s*([A-Z][A-Za-z0-9&.,'\- ]{2,90}?"
    r"(?:LLP|L\.L\.P\.|&\s*Co\.?|and\s+Co(?:mpany)?\.?|&\s*Associates|Associates|Chartered\s+"
    r"Accountants))")


def parse_auditor(text: str) -> dict[str, Any]:
    m = _FIRM.search(re.sub(r"\s+", " ", text))
    name = clean(m.group(1)) if m else None
    return {"auditor_name": name.strip(" ,.") if name else None}


def parse_rating(text: str) -> dict[str, Any]:
    info = classify.classify_rating_text(re.sub(r"\s+", " ", text[:8000]))
    return {"agency": info.agency, "action": info.action, "new_rating": info.new_rating,
            "ratings": info.ratings[:12], "actions": info.actions,
            "issuer_not_cooperating": info.issuer_not_cooperating, "outlook": info.outlook,
            "old_rating": info.old_rating, "notches": info.notches}


def parse_for(purpose: str, pdf_bytes: bytes, ann: dict) -> tuple[dict[str, Any], bool]:
    """Parse one attachment for one purpose: (result, useful?)."""
    text, tables = pdf_text_tables(pdf_bytes)
    return parse_extracted(purpose, text, tables, ann)


def parse_extracted(purpose: str, text: str, tables: list, ann: dict
                    ) -> tuple[dict[str, Any], bool]:
    if purpose == "pref":
        result = extract_allottees(text, tables)
        return result, bool(result["allottees"])
    if purpose == "candidate":
        result = parse_candidate(text, tables, ann)
        return result, bool(result.get("is_pref"))
    if purpose == "auditor":
        result = parse_auditor(text)
        return result, bool(result["auditor_name"])
    if purpose == "rating":
        result = parse_rating(text)
        return result, result["action"] is not None
    raise ValueError(purpose)


# -- queue ----------------------------------------------------------------------------------

# Postal ballots are left out: a sample found none about a preferential issue, and their
# notices are large.
CANDIDATE_SUBCATS = (
    "allotment of equity shares", "allotment of warrants", "allotment of securities",
    "preferential issue", "issue of securities", "raising of funds", "egm",
)
_FUNDRAISE = "(allot|warrant|preferential|fund rais|raising of funds|issue of)"
_CLS = "list_contains(CAST(a.payload->'classified_as' AS VARCHAR[]), '{}')"


def _where(purpose: str) -> str:
    if purpose == "pref":
        return "AND " + _CLS.format("preferential_allotment")
    if purpose == "auditor":
        return ("AND EXISTS (SELECT 1 FROM events e WHERE e.source = 'bse_ann' AND "
                "e.event_type = 'auditor_resignation' AND e.natural_key = a.natural_key AND "
                "json_extract_string(e.payload, '$.auditor_name') = 'unknown')")
    if purpose == "rating":
        return ("AND (" + _CLS.format("rating_notice") + " OR EXISTS (SELECT 1 FROM events e "
                "WHERE e.source = 'bse_ann' AND e.event_type = 'rating_action' AND "
                "e.natural_key = a.natural_key AND "
                "json_extract_string(e.payload, '$.new_rating') IS NULL))")
    if purpose == "candidate":
        subcats = ", ".join(f"'{s}'" for s in CANDIDATE_SUBCATS)
        sub = "lower(json_extract_string(a.payload, '$.subcategory'))"
        text = ("lower(coalesce(json_extract_string(a.payload, '$.subject'), '') || ' ' || "
                "coalesce(json_extract_string(a.payload, '$.more'), ''))")
        return (f"AND NOT {_CLS.format('preferential_allotment')} AND ({sub} IN ({subcats}) OR "
                f"({sub} IN ('outcome of board meeting', 'outcome without intimation', "
                f"'board meeting', 'general') AND regexp_matches({text}, '{_FUNDRAISE}')))")
    raise ValueError(purpose)


def pending(store: LockedStore, purpose: str, limit: int | None = None) -> list[dict]:
    """Announcements needing their attachment for `purpose` and not yet parsed for it."""
    order = "a.first_public_at DESC"
    if purpose == "candidate":
        # Allotments and EGM notices first; postal ballots (rarely a preferential issue) last.
        sub = "lower(json_extract_string(a.payload, '$.subcategory'))"
        order = (f"CASE WHEN {sub} LIKE 'allotment%' OR {sub} IN ('preferential issue', "
                 f"'issue of securities', 'raising of funds') THEN 0 WHEN {sub} = 'egm' THEN 1 "
                 f"WHEN {sub} = 'postal ballot' THEN 3 ELSE 2 END, " + order)
    # Pick and sort the keys first, then load payloads for those only: sorting ~2M announcements
    # with their payloads attached needs more than the CLI's 1 GB DuckDB limit.
    sql = ("SELECT a.natural_key FROM events a WHERE a.source = 'bse_ann' "
           "AND a.event_type = 'announcement' "
           "AND json_extract_string(a.payload, '$.attachment_url') IS NOT NULL "
           "AND NOT EXISTS (SELECT 1 FROM fil_pdf p WHERE p.news_id = a.natural_key "
           "AND p.purpose = ?) " + _where(purpose) + " ORDER BY " + order)
    if limit:
        sql += f" LIMIT {int(limit)}"
    keys = [r[0] for r in store.execute(sql, [purpose])]
    payloads: dict[str, str] = {}
    for i in range(0, len(keys), 1000):
        payloads.update(store.execute(
            "SELECT natural_key, payload FROM events WHERE source = 'bse_ann' AND "
            "event_type = 'announcement' AND natural_key IN (SELECT unnest(?::VARCHAR[]))",
            [keys[i:i + 1000]]))
    return [{"news_id": k, "payload": json.loads(payloads[k])} for k in keys if k in payloads]


def _download(store: LockedStore, fetcher: Fetcher, news_id: str, url: str
              ) -> tuple[bytes, bool]:
    """(bytes, already kept on disk?)"""
    existing = find_raw(SRC_PDF, f"{news_id}.pdf")
    if existing is not None:
        return existing.read_bytes(), True
    try:
        res = request(fetcher, url, referer=BSE_REFERER)
    except FetchError as exc:
        store.log_fetch(SRC_PDF, news_id, "error", error=str(exc)[:500])
        raise
    return res.content, False


def _keep(store: LockedStore, news_id: str, purpose: str, content: bytes, text: str,
          useful: bool) -> str:
    fetched_at = now_ist()
    if useful or purpose == "pref":
        path, digest = save_raw(SRC_PDF, news_id, content, "pdf", fetched_at=fetched_at)
    else:
        path, digest = save_raw(SRC_PDF_TEXT, f"{news_id}_{purpose}",
                                gzip.compress(text.encode("utf-8")), "txt.gz",
                                fetched_at=fetched_at)
    store.log_fetch(SRC_PDF, news_id, "ok", raw_path=path, sha256=digest, fetched_at=fetched_at)
    log.info("fetched %s %s (%d bytes, kept %s)", SRC_PDF, news_id, len(content), path.name)
    return str(path)


def process(store: LockedStore, fetcher: Fetcher, purpose: str,
            limit: int | None = None) -> list[str]:
    """Fetch and parse attachments for one purpose; returns the news ids handled."""
    ensure_tables(store)
    handled = []
    for it in pending(store, purpose, limit):
        news_id, ann = it["news_id"], it["payload"]
        size = num((ann.get("raw") or {}).get("Fld_Attachsize"))
        path = None
        if purpose != "pref" and size and size > MAX_BYTES:
            result, status, err = {"bytes": size}, "skipped", "attachment too large"
        else:
            try:
                content, kept = _download(store, fetcher, news_id, ann["attachment_url"])
                if len(content) > MAX_PARSE_BYTES:
                    # BSE often lists no size, so check the download. A preferential PDF is kept.
                    result, status = {"bytes": len(content)}, "skipped"
                    err = "attachment too large to parse"
                    if purpose == "pref" and not kept:
                        path = _keep(store, news_id, purpose, content, "", False)
                else:
                    text, tables = pdf_text_tables(content)
                    result, ok = parse_extracted(purpose, text, tables, ann)
                    status, err = ("ok" if ok else "none"), None
                    path = None if kept else _keep(store, news_id, purpose, content, text, ok)
            except FetchError as exc:
                if exc.status is None:
                    # Network down: leave it queued for the next pass rather than mark it failed.
                    log.warning("pdf %s %s: network failure, left queued: %s", purpose, news_id,
                                exc)
                    continue
                result, status, err = {}, "error", str(exc)
            except Exception as exc:  # noqa: BLE001 - broken PDFs raise arbitrary pdfminer errors
                log.warning("pdf parse failed %s %s: %s", purpose, news_id, exc)
                result, status, err = {}, "error", f"parse: {exc}"
        store.execute("INSERT OR REPLACE INTO fil_pdf VALUES (?, ?, ?, ?, ?, ?, ?)",
                      [news_id, purpose, status, json.dumps(result, default=str), path, now_ist(),
                       err[:500] if err else None])
        handled.append(news_id)
    log.info("pdf %s: %d attachments handled", purpose, len(handled))
    return handled


def load_cache(store: LockedStore) -> dict[str, dict[str, dict]]:
    """purpose -> news_id -> parsed result, for folding into announcement events."""
    ensure_tables(store)
    cache: dict[str, dict[str, dict]] = {p: {} for p in PURPOSES}
    for news_id, purpose, result in store.execute(
            "SELECT news_id, purpose, result FROM fil_pdf WHERE status IN ('ok', 'none')"):
        cache.setdefault(purpose, {})[news_id] = json.loads(result or "{}")
    return cache


def rebuild_events(store: LockedStore, resolver: Any, news_ids: list[str] | None = None) -> int:
    """Re-emit announcements (and their finer events) for news ids whose PDFs were parsed."""
    from alphaprint.engine.filings import bse

    cache = load_cache(store)
    ids = sorted(set(news_ids)) if news_ids is not None else \
        sorted({k for c in cache.values() for k in c})
    n = 0
    for i in range(0, len(ids), 500):
        chunk = ids[i:i + 500]
        rows = store.execute(
            "SELECT fetched_at, payload FROM events WHERE source = 'bse_ann' AND "
            "event_type = 'announcement' AND list_contains(?::VARCHAR[], natural_key)", [chunk])
        events = []
        for fetched_at, payload in rows:
            p = json.loads(payload)
            row = {**(p.get("raw") or {}), "HEADLINE": p.get("headline"), "MORE": p.get("more")}
            events.extend(bse.announcement_events(row, _aware(fetched_at), resolver, cache))
        n += store.upsert_events(events)
    return n


def run_all(store: LockedStore, fetcher: Fetcher, resolver: Any,
            limit: int | None = None) -> int:
    handled: list[str] = []
    for purpose in PURPOSES:
        handled += process(store, fetcher, purpose, limit)
    if handled:
        rebuild_events(store, resolver, handled)
    return len(handled)


def _aware(ts: Any) -> Any:
    from alphaprint.core.config import IST

    return ts if getattr(ts, "tzinfo", None) else ts.replace(tzinfo=IST)
