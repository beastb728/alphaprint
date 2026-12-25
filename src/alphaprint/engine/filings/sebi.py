"""SEBI enforcement orders from the RSS feed and the archive listing pages.

- RSS: https://www.sebi.gov.in/sebirss.xml (latest ~30 items of every kind; orders are the
  links under /enforcement/orders/).
- Listing: POST https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp with
  sid=2 (Enforcement), ssid=9 (Orders), smid=<sub-section>, next=n, doDirect=<page index>
  (25 rows a page, newest first). No login or captcha (the captcha on the site guards only
  the user-login modal).

Entity names come from the order title ('... in the matter of X', '... in respect of A, B');
an order is linked to an ISIN when a named entity matches a listed company's name exactly
(after normalisation). Orders naming no listed company are kept with isin/symbol empty.

Point in time: date only. first_public_at = fetch time if seen live that day, else end of the
listed day (23:59:59 IST), pit_estimated=True.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date, datetime, timedelta

import feedparser
from bs4 import BeautifulSoup

from alphaprint.core.http import FetchError
from alphaprint.core.models import Event, EventType
from alphaprint.core.timeutil import now_ist
from alphaprint.engine.filings.common import (
    FilingsFetcher,
    LockedStore,
    clean,
    done_keys,
    fetch_raw,
    file_fetched_at,
    log,
    pit_from_date,
    raw_files,
    set_progress,
)
from alphaprint.engine.filings.refdata import Resolver

SRC_SEBI = "sebi_orders"
SRC_SEBI_RSS = "sebi_rss"
RSS_URL = "https://www.sebi.gov.in/sebirss.xml"
LIST_URL = "https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp"
LIST_REFERER = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=2&ssid=9&smid=0"

SUBSECTIONS = {
    1: "Orders of SAT",
    2: "Orders of Chairperson/Members",
    3: "Settlement Orders",
    146: "Settlement Orders (Tribunal or Court)",
    6: "Orders of AO",
    7: "Orders of Courts",
    77: "Orders of Special Courts",
    133: "Orders of ED / CGM",
    138: "Orders under Reg 30A (Intermediaries)",
}

_ID = re.compile(r"_(\d+)\.html?$")
_MATTER = re.compile(r"in\s+the\s+matter\s+of\s+(.+)$", re.IGNORECASE)
_RESPECT = re.compile(r"in\s+respect\s+of\s+(.+?)(?:\s+in\s+the\s+matter\s+of|$)", re.IGNORECASE)
_AGAINST = re.compile(r"\bagainst\s+(.+?)(?:\s+in\s+the\s+matter\s+of|$)", re.IGNORECASE)
_PHRASES = re.compile(
    r"\s+(?:in\s+the\s+matter\s+of|in\s+respect\s+of|against|in\s+the\s+case\s+of"
    r"|dealings?\s+in(?:\s+the)?(?:\s+(?:scrip|shares|securities)\s+of)?"
    r"|(?:scrip|shares|securities)\s+of|filed\s+by|for)\s+", re.IGNORECASE)
_LTD = re.compile(r"\b(?:Limited|Ltd\.?)$", re.IGNORECASE)
_HONORIFIC = re.compile(r"^(m/s\.?|mr\.?|ms\.?|mrs\.?|shri|smt\.?|dr\.?)\s+", re.IGNORECASE)
_SCRIP = re.compile(
    r"^(?:the\s+)?(?:(?:dealings?|trading)(?:\s+activities)?\s+(?:in|of)\s+(?:the\s+)?)?"
    r"(?:(?:scrip|shares|securities|stock)\s+of\s+)?", re.IGNORECASE)
_RSS_DATE = re.compile(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*,?\s+(\d{4})")


def order_type(title: str, smid: int | None = None) -> str:
    t = title.lower()
    if re.search(r"ex[-\s]?parte|interim", t):
        return "interim"
    if "confirmatory" in t:
        return "confirmatory"
    if "settlement" in t or smid in (3, 146):
        return "settlement"
    if "adjudicat" in t or smid == 6:
        return "adjudication"
    if "exemption" in t:
        return "exemption"
    if "revocation" in t or "revoking" in t:
        return "revocation"
    if "final order" in t:
        return "final"
    if re.search(r"appeal\s+no", t) or smid == 1:
        return "sat"
    if smid in (7, 77):
        return "court"
    if "order" in t:
        return "order"
    return "other"


def _split_names(text: str) -> list[str]:
    text = re.sub(r"\(PAN[^)]*\)", " ", text, flags=re.IGNORECASE)
    parts = re.split(r",\s*|\s+and\s+|;\s*", text)
    out = []
    for p in parts:
        p = _HONORIFIC.sub("", p.strip(" .:-")).strip()
        if p and not re.match(r"^(others?|ors\.?|etc\.?)$", p, re.IGNORECASE) and len(p) > 2:
            out.append(p)
    return out


def entities_from_title(title: str) -> dict[str, list[str] | str | None]:
    t = clean(title) or ""
    matter = None
    m = _MATTER.search(t)
    if m:
        matter = _SCRIP.sub("", m.group(1), count=1).strip(" .")
    respondents: list[str] = []
    for pat in (_RESPECT, _AGAINST):
        m = pat.search(t)
        if m:
            respondents.extend(_split_names(m.group(1)))
    companies: list[str] = []
    for seg in _PHRASES.split(t)[1:]:
        seg = seg.strip(" .")
        for piece in [seg, *_split_names(seg)]:
            piece = _HONORIFIC.sub("", piece).strip(" .,")
            if _LTD.search(piece) and piece not in companies:
                companies.append(piece)
    return {"matter": matter, "respondents": respondents, "companies": companies}


def link_listed(ents: dict, resolver: Resolver) -> tuple[str | None, str | None, str | None]:
    """First named entity that is a listed company: (isin, nse_symbol, matched_name)."""
    candidates: list[str] = []
    if ents.get("matter"):
        candidates.append(ents["matter"])  # type: ignore[arg-type]
    candidates.extend(ents.get("companies") or [])  # type: ignore[arg-type]
    candidates.extend(ents.get("respondents") or [])  # type: ignore[arg-type]
    for name in candidates:
        isin, sym = resolver.from_name(name)
        if isin or sym:
            return isin, sym, name
    return None, None, None


def _order_event(title: str, url: str, listed_on: date, fetched_at: datetime,
                 resolver: Resolver, smid: int | None, via: str) -> Event | None:
    title = clean(title) or ""
    if not title or not url:
        return None
    m = _ID.search(url)
    key = m.group(1) if m else url.strip()  # some orders link straight to a PDF
    ents = entities_from_title(title)
    isin, sym, matched = link_listed(ents, resolver)
    first_public, estimated = pit_from_date(listed_on, fetched_at)
    return Event(
        source=SRC_SEBI, event_type=EventType.SEBI_ORDER, natural_key=key,
        event_date=listed_on, first_public_at=first_public, fetched_at=fetched_at,
        payload={
            "title": title,
            "order_type": order_type(title, smid),
            "section": SUBSECTIONS.get(smid) if smid else None,
            "matter": ents["matter"],
            "respondents": ents["respondents"],
            "companies": ents["companies"],
            "linked_entity": matched,
            "url": url,
            "listed_on": listed_on.isoformat(),
            "collected_via": via,
        },
        isin=isin, symbol=sym, exchange=None, source_url=url, pit_estimated=estimated,
    )


# -- RSS ------------------------------------------------------------------------------------

def parse_rss(content: bytes, fetched_at: datetime, resolver: Resolver) -> list[Event]:
    feed = feedparser.parse(content)
    out = []
    for e in feed.entries:
        link = e.get("link") or ""
        if "/enforcement/orders/" not in link:
            continue
        # SEBI writes '24 Dec, 2026 +0530', which feedparser does not parse; take the date as
        # written (IST), falling back to the fetch date.
        listed_on = _rss_date(e.get("published")) or fetched_at.date()
        ev = _order_event(e.get("title") or "", link, listed_on, fetched_at, resolver, None,
                          "rss")
        if ev:
            out.append(ev)
    return out


def _rss_date(text: str | None) -> date | None:
    m = _RSS_DATE.search(text or "")
    if not m:
        return None
    try:
        return datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%d %b %Y").date()
    except ValueError:
        return None


# -- listing pages --------------------------------------------------------------------------

def list_body(smid: int, page_index: int) -> dict[str, str]:
    return {
        "nextValue": "1", "next": "n" if page_index > 0 else "s", "search": "",
        "fromDate": "", "toDate": "", "fromYear": "", "toYear": "", "deptId": "-1",
        "sid": "2", "ssid": "9", "smid": str(smid), "ssidhidden": "9", "intmid": "-1",
        "sText": "Enforcement", "ssText": "Orders", "smText": SUBSECTIONS.get(smid, ""),
        "doDirect": str(page_index) if page_index > 0 else "-1",
    }


def parse_listing(content: bytes) -> tuple[list[tuple[date, str, str]], int | None]:
    html = content.decode("utf-8", errors="replace").split("#@#")[0]
    total = None
    m = re.search(r"of\s+([\d,]+)\s+records", html)
    if m:
        total = int(m.group(1).replace(",", ""))
    soup = BeautifulSoup(html, "lxml")
    rows = []
    for tr in soup.find_all("tr"):
        tds = tr.find_all("td")
        a = tr.find("a", href=True)
        if len(tds) < 2 or a is None:
            continue
        try:
            d = datetime.strptime(tds[0].get_text(strip=True), "%b %d, %Y").date()
        except ValueError:
            continue
        title = a.get("title") or a.get_text(" ", strip=True)
        rows.append((d, clean(title) or "", a["href"].strip()))
    return rows, total


def collect_listing(store: LockedStore, fetcher: FilingsFetcher, resolver: Resolver,
                    start: date, end: date, smids: Iterable[int] = tuple(SUBSECTIONS),
                    max_pages: int | None = None, force: bool = False) -> int:
    """Page through each sub-section newest first.

    First run: until two whole pages predate `start`; then the sub-section is marked complete.
    Later runs: stop at the first page whose orders are all already stored (caught up).
    Listing pages shift as new orders arrive at the top, so page keys are only a log.
    """
    finished = set() if force else done_keys(store, SRC_SEBI)
    total = 0
    for smid in smids:
        complete_key = f"smid{smid}_complete"
        incremental = complete_key in finished
        page, pages, older_pages, reached_start = 0, None, 0, False
        while pages is None or page < pages:
            if max_pages is not None and page >= max_pages:
                break
            key = f"smid{smid}_p{page}"
            try:
                raw = fetch_raw(store, fetcher, SRC_SEBI, key, LIST_URL, "html",
                                post_data=list_body(smid, page), referer=LIST_REFERER,
                                headers={"Content-Type": "application/x-www-form-urlencoded"})
            except FetchError as exc:
                set_progress(store, SRC_SEBI, key, "error", None, error=str(exc))
                break
            rows, n_records = parse_listing(raw.content)
            if pages is None:
                pages = -(-(n_records or 0) // 25)
            events = [ev for d, title, url in rows if start <= d <= end
                      for ev in [_order_event(title, url, d, raw.fetched_at, resolver, smid,
                                              "listing")] if ev]
            new = _count_new(store, events)
            total += store.upsert_events(events)
            set_progress(store, SRC_SEBI, key, "partial", len(events), [str(raw.path)],
                         raw.fetched_at)
            if not rows:
                reached_start = True
                break
            if incremental and rows and new == 0:
                break  # caught up with what earlier runs stored
            older_pages = older_pages + 1 if max(d for d, _, _ in rows) < start else 0
            if older_pages >= 2:
                reached_start = True
                break
            page += 1
        if reached_start or (pages is not None and page >= pages):
            set_progress(store, SRC_SEBI, complete_key, "done", page + 1, None, now_ist())
        log.info("sebi smid=%s: %d pages read", smid, page + 1)
    return total


def _count_new(store: LockedStore, events: list[Event]) -> int:
    if not events:
        return 0
    ids = [e.event_id for e in events]
    known = store.execute("SELECT count(*) FROM events WHERE list_contains(?::VARCHAR[], "
                          "event_id)", [ids])[0][0]
    return len(ids) - known


def collect_rss(store: LockedStore, fetcher: FilingsFetcher, resolver: Resolver) -> int:
    key = f"rss_{now_ist():%Y%m%d_%H%M}"
    raw = fetch_raw(store, fetcher, SRC_SEBI_RSS, key, RSS_URL, "xml")
    n = store.upsert_events(parse_rss(raw.content, raw.fetched_at, resolver))
    set_progress(store, SRC_SEBI_RSS, key, "done", n, [str(raw.path)], raw.fetched_at)
    return n


def reparse(store: LockedStore, resolver: Resolver) -> int:
    n = 0
    for path in raw_files(SRC_SEBI_RSS, "*.xml"):
        n += store.upsert_events(parse_rss(path.read_bytes(), file_fetched_at(path), resolver))
    for path in raw_files(SRC_SEBI, "smid*.html"):
        m = re.match(r"smid(\d+)_p", path.stem)
        smid = int(m.group(1)) if m else None
        rows, _ = parse_listing(path.read_bytes())
        fetched = file_fetched_at(path)
        n += store.upsert_events([ev for d, t, u in rows
                                  for ev in [_order_event(t, u, d, fetched, resolver, smid,
                                                          "listing")] if ev])
    return n


def daily(store: LockedStore, fetcher: FilingsFetcher, resolver: Resolver) -> int:
    n = collect_rss(store, fetcher, resolver)
    today = now_ist().date()
    n += collect_listing(store, fetcher, resolver, today - timedelta(days=365), today)
    return n
