"""Credit-rating actions from CRISIL Ratings' public rationale listing.

Endpoint (JSON, no login):
  https://www.crisilratings.com/content/crisilratings/en/home/our-business/ratings/
      rating-rationale/_jcr_content/wrapper_100_par/ratingresultlisting.results.json
      ?cmd=RR&start=<from>&limit=<to>&filters={"fromDate":"MM/DD/YYYY","toDate":"MM/DD/YYYY"}
  ('start' and 'limit' are slice bounds: rows [start, limit) of the filtered list)
Each row: companyName, ratingDate ('Dec 24, 2026'), heading ('<Company>:<action text>'),
ratingFileName (rationale HTML under /mnt/winshare/Ratings/RatingList/RatingDocs/).

Caveat: the listing keeps only each company's latest rationale, so history before the current
year is survivorship-biased (a company re-rated in 2026 shows no 2020 row). Collected daily from
now on, it is complete. BSE 'Credit Rating' announcements (bse.py) cover listed companies'
history across all agencies with exact timestamps.

Point in time: date only. first_public_at = fetch time if seen live on that day, else the end of
the rating day (23:59:59 IST) with pit_estimated=True.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date, datetime
from urllib.parse import quote

from alphaprint.core.http import FetchError
from alphaprint.core.models import Event, EventType
from alphaprint.core.timeutil import now_ist
from alphaprint.engine.filings.classify import classify_rating_text
from alphaprint.engine.filings.common import (
    JSON_ACCEPT,
    FilingsFetcher,
    LockedStore,
    clean,
    done_keys,
    fetch_raw,
    file_fetched_at,
    log,
    month_windows,
    pit_from_date,
    raw_files,
    set_progress,
    window_status,
)
from alphaprint.engine.filings.refdata import Resolver, norm_name

SRC_CRISIL = "crisil"
LIST_URL = ("https://www.crisilratings.com/content/crisilratings/en/home/our-business/ratings/"
            "rating-rationale/_jcr_content/wrapper_100_par/ratingresultlisting.results.json")
DOC_BASE = "https://www.crisilratings.com/mnt/winshare/Ratings/RatingList/RatingDocs/"
PAGE = 200

DDL = """
CREATE TABLE IF NOT EXISTS fil_crisil_rationales (
    pr_id VARCHAR PRIMARY KEY,
    company_code VARCHAR,
    company_name VARCHAR,
    industry VARCHAR,
    rating_date DATE,
    heading VARCHAR,
    action VARCHAR,
    new_rating VARCHAR,
    isin VARCHAR,
    symbol VARCHAR,
    doc_url VARCHAR
);
"""


def ensure_tables(store: LockedStore) -> None:
    store.execute(DDL)


def parse_crisil_date(text: str | None) -> date | None:
    if not text:
        return None
    try:
        return datetime.strptime(text.strip(), "%b %d, %Y").date()
    except ValueError:
        return None


def split_heading(heading: str, company: str | None) -> str:
    """'<Company>:<action text>' -> action text."""
    h = heading or ""
    if company and h.lower().startswith(company.lower()):
        h = h[len(company):]
    elif ":" in h:
        h = h.split(":", 1)[1]
    return h.lstrip(" :").strip()


def parse_listing(content: bytes) -> tuple[list[dict], int | None]:
    data = json.loads(content)
    if not isinstance(data, dict):
        return [], None
    return data.get("docs") or [], data.get("numFound")


def rows_to_records(docs: Iterable[dict], resolver: Resolver) -> list[dict]:
    out = []
    for d in docs:
        company = clean(d.get("companyName"))
        heading = clean(d.get("heading")) or ""
        rdate = parse_crisil_date(d.get("ratingDate")) or parse_crisil_date(d.get("transDate"))
        if not company or rdate is None:
            continue
        info = classify_rating_text(split_heading(heading, company), agency="CRISIL")
        subject = heading.split(":", 1)[0] if ":" in heading else company
        about_issuer = norm_name(subject) == norm_name(company)
        isin, symbol = resolver.from_name(company) if about_issuer else (None, None)
        fname = clean(d.get("ratingFileName"))
        out.append({
            "pr_id": clean(d.get("prId")) or f"{company}|{rdate}|{heading[:80]}",
            "company_code": clean(d.get("companyCode")),
            "company_name": company,
            "industry": clean(d.get("industryName")),
            "rating_date": rdate,
            "heading": heading,
            "action": info.action,
            "new_rating": info.new_rating,
            "ratings": info.ratings,
            "actions": info.actions,
            "issuer_not_cooperating": info.issuer_not_cooperating,
            "outlook": info.outlook,
            "old_rating": info.old_rating,
            "notches": info.notches,
            "rated_entity": subject,
            "about_issuer": about_issuer,
            "isin": isin,
            "symbol": symbol,
            "doc_url": DOC_BASE + quote(fname) if fname else None,
            "raw": d,
        })
    return out


def records_to_events(records: Iterable[dict], fetched_at: datetime) -> list[Event]:
    events = []
    for r in records:
        if r["action"] is None or not (r["isin"] or r["symbol"]):
            continue
        first_public, estimated = pit_from_date(r["rating_date"], fetched_at)
        events.append(Event(
            source=SRC_CRISIL, event_type=EventType.RATING_ACTION, natural_key=r["pr_id"],
            event_date=r["rating_date"], first_public_at=first_public, fetched_at=fetched_at,
            payload={
                "agency": "CRISIL",
                "action": r["action"],
                "new_rating": r["new_rating"],
                "ratings": r["ratings"],
                "actions": r["actions"],
                "issuer_not_cooperating": r["issuer_not_cooperating"],
                "outlook": r["outlook"],
                "old_rating": r["old_rating"],
                "notches": r["notches"],
                "company": r["company_name"],
                "heading": r["heading"],
                "industry": r["industry"],
                "rationale_url": r["doc_url"],
                "rating_source": "crisil_listing",
                "raw": r["raw"],
            },
            isin=r["isin"], symbol=r["symbol"], exchange=None, source_url=r["doc_url"],
            pit_estimated=estimated,
        ))
    return events


def _save_records(store: LockedStore, records: list[dict]) -> None:
    if not records:
        return
    with store.lock:
        store.store.con.executemany(
            "INSERT OR REPLACE INTO fil_crisil_rationales VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [[r["pr_id"], r["company_code"], r["company_name"], r["industry"], r["rating_date"],
              r["heading"], r["action"], r["new_rating"], r["isin"], r["symbol"], r["doc_url"]]
             for r in records])


def collect(store: LockedStore, fetcher: FilingsFetcher, resolver: Resolver, start: date,
            end: date, force: bool = False) -> int:
    ensure_tables(store)
    finished = set() if force else done_keys(store, SRC_CRISIL)
    total = 0
    for w_start, w_end in month_windows(start, end):
        key = f"rr_{w_start:%Y%m%d}_{w_end:%Y%m%d}"
        if key in finished:
            continue
        filters = json.dumps({"fromDate": f"{w_start:%m/%d/%Y}", "toDate": f"{w_end:%m/%d/%Y}"},
                             separators=(",", ":"))
        offset, found, paths, n = 0, None, [], 0
        try:
            while found is None or offset < found:
                # 'limit' is the end index of the slice, not a page size
                url = (f"{LIST_URL}?cmd=RR&start={offset}&limit={offset + PAGE}"
                       f"&filters={quote(filters)}")
                raw = fetch_raw(store, fetcher, SRC_CRISIL, f"{key}_o{offset}", url, "json",
                                headers=JSON_ACCEPT)
                paths.append(str(raw.path))
                docs, found = parse_listing(raw.content)
                records = rows_to_records(docs, resolver)
                _save_records(store, records)
                n += store.upsert_events(records_to_events(records, raw.fetched_at))
                if not docs:
                    break
                offset += len(docs)
                found = found or 0
        except FetchError as exc:
            set_progress(store, SRC_CRISIL, key, "error", n, paths, error=str(exc))
            continue
        except (ValueError, KeyError) as exc:
            log.exception("crisil parse failed %s", key)
            set_progress(store, SRC_CRISIL, key, "error", n, paths, error=f"parse: {exc}")
            continue
        set_progress(store, SRC_CRISIL, key, window_status(w_end), n, paths, now_ist())
        total += n
        log.info("%s %s: %d rationales listed, %d listed-company events", SRC_CRISIL, key,
                 found or 0, n)
    return total


def reparse(store: LockedStore, resolver: Resolver) -> int:
    ensure_tables(store)
    n = 0
    for path in raw_files(SRC_CRISIL, "rr_*.json"):
        docs, _ = parse_listing(path.read_bytes())
        records = rows_to_records(docs, resolver)
        _save_records(store, records)
        n += store.upsert_events(records_to_events(records, file_fetched_at(path)))
    return n


def daily(store: LockedStore, fetcher: FilingsFetcher, resolver: Resolver) -> int:
    today = now_ist().date()
    first = date(today.year, today.month, 1)
    start = date(first.year - (first.month == 1), (first.month - 2) % 12 + 1, 1) \
        if today.day <= 3 else first
    return collect(store, fetcher, resolver, start, today, force=True)
