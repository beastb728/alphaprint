"""BSE corporate announcements, 2020+, with exact IST dissemination times.

Endpoint (JSON, 50 rows a page, paced at 2 s):
  https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=N&strCat=-1
      &strPrevDate=YYYYMMDD&strToDate=YYYYMMDD&strScrip=&strSearch=P&strType=C&subcategory=-1
  Table1[0].ROWCNT is the day's total. Attachments live at
  https://www.bseindia.com/xml-data/corpfiling/{AttachLive|AttachHis}/<ATTACHMENTNAME>.

Point in time: DissemDT (exchange dissemination time, IST) is first_public_at; when absent,
News_submission_dt, then DT_TM. pit_estimated=False.

Every announcement becomes an `announcement` event (a full mirror of the feed). Announcements
the rules recognise also produce a finer event with the same natural key (the BSE NEWSID):
`preferential_allotment`, `auditor_resignation` or `rating_action`; the announcement payload
lists them under `classified_as`.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable
from datetime import date, datetime, timedelta

from alphaprint.core.http import Fetcher, FetchError
from alphaprint.core.models import Event, EventType
from alphaprint.core.timeutil import now_ist
from alphaprint.engine.filings import classify
from alphaprint.engine.filings.common import (
    BSE_HEADERS,
    BSE_REFERER,
    PARSE_ERRORS,
    LockedStore,
    clean,
    done_keys,
    fetch_raw,
    file_fetched_at,
    log,
    parse_iso_ist,
    raw_files,
    set_progress,
    window_status,
)
from alphaprint.engine.filings.refdata import Resolver

SRC_ANN = "bse_ann"
ANN_URL = ("https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno={page}"
           "&strCat=-1&strPrevDate={d}&strScrip=&strSearch=P&strToDate={d}&strType=C"
           "&subcategory=-1")
ATTACH_LIVE = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/"
ATTACH_HIS = "https://www.bseindia.com/xml-data/corpfiling/AttachHis/"
PAGE_SIZE = 50
MORE_MAX = 4000

_RAW_KEEP = ("NEWSID", "SCRIP_CD", "NEWSSUB", "DT_TM", "NEWS_DT", "CRITICALNEWS",
             "ANNOUNCEMENT_TYPE", "QUARTER_ID", "FILESTATUS", "ATTACHMENTNAME", "CATEGORYNAME",
             "SUBCATNAME", "PDFFLAG", "OLD", "SLONGNAME", "AGENDA_ID", "News_submission_dt",
             "DissemDT", "TimeDiff", "Fld_Attachsize", "NSURL", "XML_NAME", "AUDIO_VIDEO_FILE")


def attachment_url(row: dict) -> str | None:
    name = clean(row.get("ATTACHMENTNAME"))
    if not name:
        return None
    base = ATTACH_HIS if str(row.get("PDFFLAG")) == "1" else ATTACH_LIVE
    return base + name


def parse_page(content: bytes) -> tuple[list[dict], int | None]:
    data = json.loads(content)
    rows = data.get("Table") or []
    total = None
    t1 = data.get("Table1") or []
    if t1 and isinstance(t1, list):
        total = t1[0].get("ROWCNT")
    return rows, total


def _ids(row: dict, resolver: Resolver) -> tuple[str | None, str | None]:
    code = row.get("SCRIP_CD")
    isin, nse = resolver.from_scrip(code)
    if not (isin or nse):
        nse = f"BSE:{code}"  # unmapped scrip: keep it addressable, clearly not an NSE symbol
    return isin, nse


PdfCache = dict[str, dict[str, dict]]  # purpose -> news_id -> parsed attachment (pdfs.py)


def announcement_events(row: dict, fetched_at: datetime, resolver: Resolver,
                        pdf_cache: PdfCache | None = None) -> list[Event]:
    news_id = clean(row.get("NEWSID"))
    first_public = parse_iso_ist(row.get("DissemDT")) or \
        parse_iso_ist(row.get("News_submission_dt")) or parse_iso_ist(row.get("DT_TM"))
    if not news_id or first_public is None:
        return []
    cache = {p: (pdf_cache or {}).get(p, {}).get(news_id)
             for p in ("pref", "candidate", "auditor", "rating")}
    isin, symbol = _ids(row, resolver)
    category = clean(row.get("CATEGORYNAME"))
    subcategory = clean(row.get("SUBCATNAME"))
    subject = clean(row.get("NEWSSUB"))
    headline = clean(row.get("HEADLINE"))
    more = clean(row.get("MORE"))
    body = more or headline
    att = attachment_url(row)
    base = {
        "category": category,
        "subcategory": subcategory,
        "subject": subject,
        "headline": headline,
        "bse_code": str(row.get("SCRIP_CD")),
        "bse_symbol": resolver.bse_symbol(row.get("SCRIP_CD")),
        "company": clean(row.get("SLONGNAME")),
        "news_id": news_id,
        "attachment_url": att,
        "critical": str(row.get("CRITICALNEWS")) == "1",
        "submitted_at": _iso(parse_iso_ist(row.get("News_submission_dt"))),
        "disseminated_at": _iso(parse_iso_ist(row.get("DissemDT"))),
    }
    common = {"source": SRC_ANN, "natural_key": news_id, "event_date": first_public.date(),
              "first_public_at": first_public, "fetched_at": fetched_at, "isin": isin,
              "symbol": symbol, "exchange": "BSE", "source_url": att}
    events: list[Event] = []
    classified: list[str] = []

    pref_payload = _preferential(base, att, category, subcategory, subject, body, cache,
                                 classified)
    if pref_payload is not None:
        events.append(Event(event_type=EventType.PREFERENTIAL_ALLOTMENT, payload=pref_payload,
                            **common))

    aud = classify.classify_auditor_resignation(subcategory, subject, body)
    if aud is not None:
        classified.append("auditor_resignation")
        if aud["auditor_name"] == "unknown" and (cache["auditor"] or {}).get("auditor_name"):
            aud = {**aud, "auditor_name": cache["auditor"]["auditor_name"],
                   "auditor_name_source": "pdf"}
        events.append(Event(event_type=EventType.AUDITOR_RESIGNATION,
                            payload={**base, **aud, "body": (body or "")[:MORE_MAX]}, **common))

    if classify.is_rating_notice(subcategory, subject, body):
        rating = _rating(" ".join(x for x in (subject, body) if x), cache["rating"])
        if rating is not None:
            classified.append("rating_action")
            events.append(Event(event_type=EventType.RATING_ACTION, payload={**base, **rating},
                                **common))
        else:
            classified.append("rating_notice")

    raw = {k: row.get(k) for k in _RAW_KEEP if k in row}
    events.insert(0, Event(event_type=EventType.ANNOUNCEMENT, payload={
        **base, "more": (more or "")[:MORE_MAX] or None, "classified_as": classified, "raw": raw,
    }, **common))
    return events


def _preferential(base: dict, att: str | None, category: str | None, subcategory: str | None,
                  subject: str | None, body: str | None, cache: dict[str, dict | None],
                  classified: list[str]) -> dict | None:
    pref = classify.classify_preferential(category, subcategory, subject, body)
    cand = cache["candidate"] or {}
    if pref is not None and pref.stage:
        promoter = True if pref.promoter_mentioned and not pref.non_promoter_mentioned else None
        payload = {
            **base,
            "stage": pref.stage,
            "allottees": [],
            "allottees_source": "pending_pdf" if att else "none",
            "shares": pref.shares,
            "price": pref.price,
            "instrument": pref.instrument,
            "promoter_participation": promoter,
            "promoter_mentioned": pref.promoter_mentioned,
            "classified_from": "announcement_text",
        }
        if cache["pref"] is not None:
            payload = merge_pdf_result(payload, cache["pref"])
        classified.append("preferential_allotment")
        return payload
    if cand.get("is_pref"):
        payload = {
            **base,
            "stage": cand.get("stage"),
            "allottees": [],
            "allottees_source": "pdf_none",
            "shares": cand.get("shares"),
            "price": cand.get("price"),
            "instrument": cand.get("instrument") or "equity",
            "promoter_participation": None,
            "promoter_mentioned": None,
            "classified_from": "attachment",
        }
        classified.append("preferential_allotment")
        return merge_pdf_result(payload, cand)
    if pref is not None:
        classified.append(f"preferential:{pref.note}")
    return None


def _rating(text: str, pdf: dict | None) -> dict | None:
    info = classify.classify_rating_text(text)
    out = {
        "agency": info.agency,
        "action": info.action,
        "new_rating": info.new_rating,
        "ratings": info.ratings,
        "actions": info.actions,
        "issuer_not_cooperating": info.issuer_not_cooperating,
        "outlook": info.outlook,
        "old_rating": info.old_rating,
        "notches": info.notches,
        "rating_source": "bse_announcement_text",
    }
    if pdf and pdf.get("action"):
        if out["action"] is None:
            out.update({k: pdf.get(k) for k in out if k != "rating_source"})
            out["rating_source"] = "bse_announcement_pdf"
        else:
            for k in ("agency", "new_rating", "outlook", "old_rating", "notches"):
                if out[k] is None and pdf.get(k):
                    out[k] = pdf[k]
            if not out["ratings"]:
                out["ratings"] = pdf.get("ratings") or []
    return out if out["action"] is not None else None


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


def merge_pdf_result(payload: dict, result: dict) -> dict:
    """Fold a parsed attachment (allottees, shares, price) into a preferential payload."""
    out = dict(payload)
    allottees = result.get("allottees") or []
    out["allottees"] = allottees
    out["allottees_source"] = result.get("source") or "pdf_none"
    if out.get("shares") is None and result.get("shares") is not None:
        out["shares"] = result["shares"]
    if out.get("price") is None and result.get("price") is not None:
        out["price"] = result["price"]
    if allottees:
        cats = {a.get("category") for a in allottees}
        out["promoter_participation"] = "promoter" in cats
    return out


def parse_rows(rows: Iterable[dict], fetched_at: datetime, resolver: Resolver,
               pdf_cache: PdfCache | None = None) -> list[Event]:
    out: list[Event] = []
    for row in rows:
        try:
            out.extend(announcement_events(row, fetched_at, resolver, pdf_cache))
        except ValueError as exc:  # e.g. an event without any security id
            log.warning("bse row skipped %s: %s", row.get("NEWSID"), exc)
    return out


# -- collection -----------------------------------------------------------------------------

def collect_day(store: LockedStore, fetcher: Fetcher, resolver: Resolver, day: date,
                pdf_cache: PdfCache | None = None) -> tuple[int, list[str]]:
    d = day.strftime("%Y%m%d")
    paths: list[str] = []
    n_events = 0
    page, pages = 1, 1
    seen = 0
    while page <= pages:
        key = f"ann_{d}_p{page}"
        raw = fetch_raw(store, fetcher, SRC_ANN, key, ANN_URL.format(page=page, d=d), "json",
                        headers=BSE_HEADERS, referer=BSE_REFERER)
        paths.append(str(raw.path))
        rows, total = parse_page(raw.content)
        if page == 1 and total:
            pages = max(1, math.ceil(int(total) / PAGE_SIZE))
        seen += len(rows)
        n_events += store.upsert_events(parse_rows(rows, raw.fetched_at, resolver, pdf_cache))
        if not rows:
            break
        page += 1
    return n_events, paths


def collect(store: LockedStore, fetcher: Fetcher, resolver: Resolver, start: date,
            end: date, force: bool = False, newest_first: bool = False) -> int:
    from alphaprint.engine.filings.pdfs import load_cache

    finished = set() if force else done_keys(store, SRC_ANN)
    pdf_cache = load_cache(store)
    days = []
    d = start
    while d <= end:
        days.append(d)
        d += timedelta(days=1)
    if newest_first:
        days.reverse()
    total = 0
    todo = [d for d in days if d.isoformat() not in finished]
    # A second pass retries the days whose download failed in this run (a network blip, a sleep).
    for attempt in (1, 2):
        failed: list[date] = []
        for day in todo:
            key = day.isoformat()
            try:
                n, paths = collect_day(store, fetcher, resolver, day, pdf_cache)
            except FetchError as exc:
                set_progress(store, SRC_ANN, key, "error", None, error=str(exc))
                failed.append(day)
                continue
            except PARSE_ERRORS as exc:
                log.exception("bse day failed %s", key)
                set_progress(store, SRC_ANN, key, "error", None, error=f"parse: {exc}")
                continue
            set_progress(store, SRC_ANN, key, window_status(day, settle_days=1), n, paths,
                         now_ist())
            total += n
            log.info("%s %s: %d events", SRC_ANN, key, n)
        if not failed or attempt == 2:
            break
        log.info("%s: retrying %d days whose download failed", SRC_ANN, len(failed))
        todo = failed
    return total


def reparse(store: LockedStore, resolver: Resolver) -> int:
    from alphaprint.engine.filings.pdfs import load_cache

    pdf_cache = load_cache(store)
    n = 0
    for path in raw_files(SRC_ANN, "ann_*.json"):
        rows, _ = parse_page(path.read_bytes())
        n += store.upsert_events(parse_rows(rows, file_fetched_at(path), resolver, pdf_cache))
    return n


def daily(store: LockedStore, fetcher: Fetcher, resolver: Resolver, days: int = 2) -> int:
    today = now_ist().date()
    return collect(store, fetcher, resolver, today - timedelta(days=days), today)
