"""NSE corporate filings: SEBI PIT insider trades, SAST Reg 29 stake changes, Reg 31 pledges.

Endpoints (JSON, need a warmed NSE session; paced at 3 s):
- PIT legacy  /api/corporates-pit?index=equities&from_date=DD-MM-YYYY&to_date=...   2015 .. ~Apr 2026
- PIT new     /api/corporates-pit-gg?index=equities&from_date=..&to_date=..         3 May 2026 ..
              (filing list; each filing's trades are in an XBRL file on nsearchives)
- SAST 29     /api/corporate-sast-reg29?index=equities&from_date=..&to_date=..
- SAST 31     /api/corporate-pledgedata-sast3132?index=equities&from_date=..&to_date=..

Point in time: every row carries NSE's broadcast time ('date', 'broadcastDateTime',
'timestamp', 'broadcastdate'), used as first_public_at (pit_estimated=False).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from datetime import date, datetime
from pathlib import Path
from typing import Any

from lxml import etree

from alphaprint.core.http import FetchError
from alphaprint.core.models import Event, EventType
from alphaprint.core.timeutil import now_ist
from alphaprint.engine.filings.common import (
    JSON_ACCEPT,
    PARSE_ERRORS,
    FilingsFetcher,
    LockedStore,
    clean,
    date_windows,
    done_keys,
    fetch_raw,
    file_fetched_at,
    log,
    month_windows,
    num,
    parse_iso_date,
    parse_nse_date,
    parse_nse_dt,
    raw_files,
    set_progress,
    window_status,
)
from alphaprint.engine.filings.refdata import Resolver

API = "https://www.nseindia.com/api"
PIT_LEGACY_URL = API + "/corporates-pit?index={index}&from_date={f}&to_date={t}"
PIT_GG_URL = API + "/corporates-pit-gg?index={index}&from_date={f}&to_date={t}"
SAST29_URL = API + "/corporate-sast-reg29?index={index}&from_date={f}&to_date={t}"
SAST31_URL = API + "/corporate-pledgedata-sast3132?index={index}&from_date={f}&to_date={t}"

PIT_GG_START = date(2026, 4, 1)      # new XBRL-based PIT list (first filing 3 May 2026)
PIT_LEGACY_END = date(2026, 5, 15)   # legacy list stops in late April 2026

SRC_PIT = "nse_pit"
SRC_PIT_GG = "nse_pit_gg"
SRC_PIT_XBRL = "nse_pit_xbrl"
SRC_SAST29 = "nse_sast29"
SRC_SAST31 = "nse_sast31"

INDEXES = ("equities", "sme")


# -- normalisation ----------------------------------------------------------------------------

def norm_person_category(text: str | None) -> str:
    s = (text or "").strip().lower()
    if not s or s in ("-", "na"):
        return "other"
    if "promoter group" in s or "member of promoter" in s or "promoter & promoter group" == s:
        return "promoter_group"
    if s.startswith("promoter"):
        return "promoter"
    if "immediate relative" in s:
        return "immediate_relative"
    if "key managerial" in s or s == "kmp":
        return "kmp"
    if "director" in s:
        return "director"
    if "designated" in s:
        return "designated_person"
    if "employee" in s:
        return "employee"
    return "other"


def norm_txn_type(txn: str | None, mode: str | None = None) -> str:
    t = (txn or "").strip().lower()
    m = (mode or "").strip().lower()
    joined = f"{t} {m}"
    if "invoc" in joined:
        return "pledge_invoke"
    if "revo" in joined or "release" in joined:
        return "pledge_release"
    if "pledge" in joined:
        return "pledge"
    if t in ("buy", "acquisition", "purchase") or t.startswith("buy"):
        return "buy"
    if t in ("sell", "sale", "disposal") or t.startswith("sel"):
        return "sell"
    return "other"


def norm_mode(mode: str | None) -> str:
    m = (mode or "").strip().lower()
    if not m or m in ("-", "na"):
        return "other"
    if "pledge" in m or "invoc" in m or "revok" in m or "revoc" in m:
        return "other"
    if m.startswith("market") or m == "open market" or "stock exchange" in m:
        return "market"
    if "off market" in m or "off-market" in m:
        return "off_market"
    if "preferential" in m:
        return "preferential"
    if "esop" in m or "esps" in m or "employee stock" in m:
        return "esop"
    if "inter" in m and "se" in m:
        return "inter_se"
    if "gift" in m:
        return "gift"
    if "right" in m:
        return "rights"
    if "bonus" in m:
        return "bonus"
    if "conversion" in m:
        return "conversion"
    return "other"


def norm_sast_txn(text: str | None) -> str:
    s = (text or "").strip().lower()
    if s.startswith("acq"):
        return "acquisition"
    if s.startswith(("sale", "sell", "dispos")):
        return "disposal"
    return "other"


def norm_pledge_action(text: str | None) -> str | None:
    s = (text or "").strip().lower()
    if s.startswith("creat"):
        return "creation"
    if s.startswith(("releas", "revo", "revok")):
        return "release"
    if s.startswith("invoc"):
        return "invocation"
    return None


def _resolve(resolver: Resolver, symbol: str | None, isin: str | None = None
             ) -> tuple[str | None, str | None]:
    if isin:
        i, s = resolver.from_isin(isin)
        return i, s or (symbol.strip().upper() if symbol else None)
    return resolver.from_nse_symbol(symbol)


def _rows(content: bytes) -> list[dict]:
    data = json.loads(content)
    if isinstance(data, dict):
        return data.get("data") or []
    return data


# -- PIT legacy -----------------------------------------------------------------------------

def parse_pit_legacy(content: bytes, fetched_at: datetime, resolver: Resolver,
                     source_url: str | None = None) -> list[Event]:
    events = []
    for r in _rows(content):
        broadcast = parse_nse_dt(r.get("date"))
        symbol = clean(r.get("symbol"))
        if broadcast is None or not symbol:
            continue
        isin, sym = _resolve(resolver, symbol)
        txn_from = parse_nse_date(r.get("acqfromDt"))
        txn_to = parse_nse_date(r.get("acqtoDt"))
        mode_raw = clean(r.get("acqMode"))
        payload = {
            "person_name": clean(r.get("acqName")),
            "person_category": norm_person_category(r.get("personCategory")),
            "txn_type": norm_txn_type(r.get("tdpTransactionType"), mode_raw),
            "mode": norm_mode(mode_raw),
            "quantity": num(r.get("secAcq")),
            "value_inr": num(r.get("secVal")),
            "pre_pct": num(r.get("befAcqSharesPer")),
            "post_pct": num(r.get("afterAcqSharesPer")),
            "pre_shares": num(r.get("befAcqSharesNo")),
            "post_shares": num(r.get("afterAcqSharesNo")),
            "txn_from": txn_from.isoformat() if txn_from else None,
            "txn_to": txn_to.isoformat() if txn_to else None,
            "intimated_on": _iso(parse_nse_date(r.get("intimDt"))),
            "security_type": clean(r.get("secType")),
            "derivative_type": None if clean(r.get("derivativeType")) in (None, "-")
            else clean(r.get("derivativeType")),
            "trade_exchange": clean(r.get("exchange")),
            "regulation": clean(r.get("anex")),
            "company": clean(r.get("company")),
            "xbrl_url": clean(r.get("xbrl")),
            "filing_id": clean(r.get("pid")),
            "raw": r,
        }
        key = clean(r.get("did")) or f"{r.get('pid')}|{payload['person_name']}|{txn_to}"
        events.append(Event(
            source=SRC_PIT, event_type=EventType.INSIDER_TRADE, natural_key=key,
            event_date=txn_to or broadcast.date(), first_public_at=broadcast,
            fetched_at=fetched_at, payload=payload, isin=isin, symbol=sym or symbol,
            exchange="NSE", source_url=payload["xbrl_url"] or source_url,
        ))
    return events


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


# -- PIT new (list + XBRL) ------------------------------------------------------------------

_XBRL_NS_LOCAL = re.compile(r"^\{[^}]+\}")


def parse_pit_xbrl(content: bytes) -> dict[str, Any]:
    """Parse one PIT V2 XBRL instance: filing-level facts and one dict per disclosure context."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
    root = etree.fromstring(content, parser)
    main: dict[str, str] = {}
    disclosures: dict[str, dict[str, str]] = {}
    for el in root:
        if not isinstance(el.tag, str):
            continue
        ctx = el.get("contextRef")
        if not ctx:
            continue
        name = _XBRL_NS_LOCAL.sub("", el.tag)
        text = (el.text or "").strip()
        if ctx == "MainI":
            main[name] = text
        else:
            disclosures.setdefault(ctx, {})[name] = text
    return {"main": main, "disclosures": disclosures}


def _pct(fraction: str | None) -> float | None:
    """XBRL 'pure' shareholding fractions (0.0435) -> percent (4.35)."""
    v = num(fraction)
    return None if v is None else round(v * 100, 6)


def pit_gg_events(item: dict, xbrl: dict[str, Any], fetched_at: datetime, resolver: Resolver
                  ) -> list[Event]:
    broadcast = parse_nse_dt(item.get("broadcastDateTime")) or \
        parse_nse_dt(item.get("exchdisstime"))
    if broadcast is None:
        return []
    main = xbrl["main"]
    symbol = clean(item.get("symbol")) or clean(main.get("Symbol"))
    isin_raw = clean(main.get("ISINCode"))
    isin, sym = _resolve(resolver, symbol, isin_raw)
    if not (isin or sym or symbol):
        return []
    events = []
    for ctx, d in sorted(xbrl["disclosures"].items()):
        if not d.get("NameOfThePerson") and not d.get("SecuritiesAcquiredOrDisposedNumberOfSecurity"):
            continue
        mode_raw = clean(d.get("ModeOfAcquisitionOrDisposal"))
        txn_raw = clean(d.get("SecuritiesAcquiredOrDisposedTransactionType"))
        txn_from = parse_iso_date(
            d.get("DateOfAllotmentAdviceOrAcquisitionOfSharesOrSaleOfSharesSpecifyFromDate"))
        txn_to = parse_iso_date(
            d.get("DateOfAllotmentAdviceOrAcquisitionOfSharesOrSaleOfSharesSpecifyToDate"))
        payload = {
            "person_name": clean(d.get("NameOfThePerson")),
            "person_category": norm_person_category(d.get("CategoryOfPerson")),
            "txn_type": norm_txn_type(txn_raw, mode_raw),
            "mode": norm_mode(mode_raw),
            "quantity": num(d.get("SecuritiesAcquiredOrDisposedNumberOfSecurity")),
            "value_inr": num(d.get("SecuritiesAcquiredOrDisposedValueOfSecurity")),
            "pre_pct": _pct(d.get("SecuritiesHeldPriorToAcquisitionOrDisposalPercentageOfShareholding")),
            "post_pct": _pct(d.get("SecuritiesHeldPostAcquistionOrDisposalPercentageOfShareholding")),
            "pre_shares": num(d.get("SecuritiesHeldPriorToAcquisitionOrDisposalNumberOfSecurity")),
            "post_shares": num(d.get("SecuritiesHeldPostAcquistionOrDisposalNumberOfSecurity")),
            "txn_from": _iso(txn_from),
            "txn_to": _iso(txn_to),
            "intimated_on": _iso(parse_iso_date(d.get("DateOfIntimationToCompany"))),
            "security_type": clean(d.get("TypeOfInstrument")),
            "trade_exchange": clean(d.get("ExchangeOnWhichTheTradeWasExecuted")),
            "regulation": clean(item.get("regulation")) or clean(main.get("DisclosureUnderRegulation")),
            "submission": clean(item.get("typeOfSubmission")),
            "revision_of": clean(item.get("prevAppId")),
            "company": clean(item.get("companyName")) or clean(main.get("NameOfTheCompany")),
            "bse_code": clean(main.get("ScripCode")),
            "filing_id": clean(item.get("appId")),
            "xbrl_url": clean(item.get("xmlFileName")),
            "raw": {"item": item, "disclosure": d, "filing": main},
        }
        events.append(Event(
            source=SRC_PIT_GG, event_type=EventType.INSIDER_TRADE,
            natural_key=f"{item.get('appId')}|{ctx}",
            event_date=txn_to or broadcast.date(), first_public_at=broadcast,
            fetched_at=fetched_at, payload=payload, isin=isin, symbol=sym or symbol,
            exchange="NSE", source_url=payload["xbrl_url"],
        ))
    return events


def xbrl_key(item: dict) -> str:
    url = item.get("xmlFileName") or ""
    stem = Path(url).stem if url else ""
    return stem or f"IT_app_{item.get('appId')}"


# -- SAST Reg 29 ----------------------------------------------------------------------------

def parse_sast29(content: bytes, fetched_at: datetime, resolver: Resolver,
                 source_url: str | None = None) -> list[Event]:
    events = []
    for r in _rows(content):
        broadcast = parse_nse_dt(r.get("timestamp")) or parse_nse_dt(r.get("sysTime")) or \
            parse_nse_dt(r.get("time"))
        symbol = clean(r.get("symbol"))
        if broadcast is None or not symbol:
            continue
        isin, sym = _resolve(resolver, symbol)
        txn = norm_sast_txn(r.get("acqSaleType"))
        post = num(r.get("totAftShare"))
        acq = num(r.get("totAcqShare"))
        sold = num(r.get("totSaleShare"))
        diluted = num(r.get("totAftDiluted"))
        if not post and diluted:  # some filings put the stake only in the diluted column
            post = diluted
            acq = num(r.get("totAcqDiluted")) if acq is not None else acq
            sold = num(r.get("totSaleDiluted")) if sold is not None else sold
        if post is None:
            pre = None
        elif txn == "acquisition" and acq is not None:
            pre = round(post - acq, 4)
        elif txn == "disposal" and sold is not None:
            pre = round(post + sold, 4)
        else:
            pre = None
        dates = clean(r.get("acquirerDate")) or ""
        parts = [p.strip() for p in dates.split(" to ")] if dates else []
        d_from = parse_nse_date(parts[0]) if parts else None
        d_to = parse_nse_date(parts[-1]) if parts else None
        payload = {
            "acquirer_name": clean(r.get("acquirerName")),
            "txn_type": txn,
            "pre_pct": pre,
            "post_pct": post,
            "change_pct": acq if txn == "acquisition" else (-sold if sold is not None else None),
            "shares_acquired": num(r.get("noOfShareAcq")),
            "shares_sold": num(r.get("noOfShareSale")),
            "shares_after": num(r.get("noOfShareAft")),
            "post_pct_diluted": num(r.get("totAftDiluted")),
            "mode": clean(r.get("acquisitionMode")),
            "is_promoter": (clean(r.get("promoterType")) or "").upper() == "Y",
            "regulation": clean(r.get("regType")),
            "instrument": clean(r.get("acqType")),
            "txn_from": _iso(d_from),
            "txn_to": _iso(d_to),
            "company": clean(r.get("company")),
            "attachment_url": clean(r.get("attachement")),
            "filing_id": clean(r.get("application_no")),
            "raw": r,
        }
        key = f"{r.get('application_no')}|{payload['acquirer_name']}|{txn}"
        events.append(Event(
            source=SRC_SAST29, event_type=EventType.SAST_DISCLOSURE, natural_key=key,
            event_date=d_to or broadcast.date(), first_public_at=broadcast,
            fetched_at=fetched_at, payload=payload, isin=isin, symbol=sym or symbol,
            exchange="NSE", source_url=payload["attachment_url"] or source_url,
        ))
    return events


# -- SAST Reg 31 (encumbrance events) -------------------------------------------------------

def parse_sast31(content: bytes, fetched_at: datetime, resolver: Resolver,
                 source_url: str | None = None) -> list[Event]:
    events = []
    for r in _rows(content):
        broadcast = parse_nse_dt(r.get("broadcastdate")) or parse_nse_dt(r.get("sysTime"))
        symbol = clean(r.get("symbol"))
        action = norm_pledge_action(r.get("eventDetailsType"))
        if broadcast is None or not symbol or action is None:
            continue
        isin, sym = _resolve(resolver, symbol)
        shares = num(r.get("eventDetailsHolding"))
        promoter_shares = num(r.get("preeventHolding"))
        d_from = parse_nse_date(r.get("eventDetailsFromDate"))
        d_to = parse_nse_date(r.get("eventDetailsToDate"))
        payload = {
            "promoter_name": clean(r.get("promoterName")),
            "action": action,
            "shares": shares,
            "encumbrance_type": (clean(r.get("eventDetailsTypeEncumb")) or "").lower() or None,
            "pct_of_capital": num(r.get("eventDetailsPerc")),
            "pct_of_promoter_holding": round(shares / promoter_shares * 100, 4)
            if shares and promoter_shares else None,
            "promoter_shares": promoter_shares,
            "promoter_pct_of_capital": num(r.get("preeventHoldingShare")),
            "encumbered_before_shares": num(r.get("encumbHolding")),
            "encumbered_before_pct": num(r.get("encumbPerc")),
            "encumbered_after_shares": num(r.get("postEventHolding")),
            "encumbered_after_pct": num(r.get("postEventHoldingPerc")),
            "counterparty": clean(r.get("eventDetailsEntity")),
            "event_from": _iso(d_from),
            "event_to": _iso(d_to),
            "reported_on": _iso(parse_nse_date(r.get("reportingDate"))),
            "company": clean(r.get("companyName")),
            "attachment_url": clean(r.get("attachment")),
            "filing_id": clean(r.get("seqId")),
            "raw": r,
        }
        key = clean(r.get("seqId")) or \
            f"{symbol}|{payload['promoter_name']}|{action}|{d_to}|{shares}"
        events.append(Event(
            source=SRC_SAST31, event_type=EventType.PLEDGE, natural_key=key,
            event_date=d_to or broadcast.date(), first_public_at=broadcast,
            fetched_at=fetched_at, payload=payload, isin=isin, symbol=sym or symbol,
            exchange="NSE", source_url=payload["attachment_url"] or source_url,
        ))
    return events


# -- collection -----------------------------------------------------------------------------

def _fmt(d: date) -> str:
    return d.strftime("%d-%m-%Y")


SIMPLE_SOURCES = {
    # source: (url template, parser, window days or 0 for monthly)
    SRC_PIT: (PIT_LEGACY_URL, parse_pit_legacy, 7),
    SRC_SAST29: (SAST29_URL, parse_sast29, 0),
    SRC_SAST31: (SAST31_URL, parse_sast31, 0),
}


def _windows(source: str, start: date, end: date) -> Iterable[tuple[date, date]]:
    days = SIMPLE_SOURCES[source][2] if source in SIMPLE_SOURCES else 7
    return date_windows(start, end, days) if days else month_windows(start, end)


def collect_simple(store: LockedStore, fetcher: FilingsFetcher, resolver: Resolver,
                   source: str, start: date, end: date, force: bool = False,
                   indexes: Iterable[str] = INDEXES) -> int:
    """Backfill one of the plain list endpoints window by window (resumable)."""
    url_t, parser, _ = SIMPLE_SOURCES[source]
    if source == SRC_PIT:
        end = min(end, PIT_LEGACY_END)
    finished = set() if force else done_keys(store, source)
    total = 0
    for w_start, w_end in _windows(source, start, end):
        for index in indexes:
            key = f"{index}_{w_start:%Y%m%d}_{w_end:%Y%m%d}"
            if key in finished:
                continue
            url = url_t.format(index=index, f=_fmt(w_start), t=_fmt(w_end))
            try:
                raw = fetch_raw(store, fetcher, source, key, url, "json", headers=JSON_ACCEPT)
            except FetchError as exc:
                set_progress(store, source, key, "error", None, error=str(exc))
                continue
            try:
                events = parser(raw.content, raw.fetched_at, resolver, url)
                n = store.upsert_events(events)
            except PARSE_ERRORS as exc:
                log.exception("parse failed %s %s", source, key)
                set_progress(store, source, key, "error", None, [str(raw.path)], raw.fetched_at,
                             f"parse: {exc}")
                continue
            set_progress(store, source, key, window_status(w_end), n, [str(raw.path)],
                         raw.fetched_at)
            total += n
            log.info("%s %s: %d events", source, key, n)
    return total


def collect_pit_gg(store: LockedStore, fetcher: FilingsFetcher, resolver: Resolver,
                   start: date, end: date, force: bool = False,
                   indexes: Iterable[str] = INDEXES) -> int:
    """New PIT system: list filings per window, then fetch each filing's XBRL once."""
    start = max(start, PIT_GG_START)
    finished = set() if force else done_keys(store, SRC_PIT_GG)
    have_xbrl = done_keys(store, SRC_PIT_XBRL)
    total = 0
    for w_start, w_end in date_windows(start, end, 7):
        for index in indexes:
            key = f"{index}_{w_start:%Y%m%d}_{w_end:%Y%m%d}"
            if key in finished:
                continue
            url = PIT_GG_URL.format(index=index, f=_fmt(w_start), t=_fmt(w_end))
            try:
                raw = fetch_raw(store, fetcher, SRC_PIT_GG, key, url, "json", headers=JSON_ACCEPT)
            except FetchError as exc:
                set_progress(store, SRC_PIT_GG, key, "error", None, error=str(exc))
                continue
            n_win, failed = 0, 0
            for item in _rows(raw.content):
                xurl = item.get("xmlFileName")
                if not xurl:
                    continue
                xkey = xbrl_key(item)
                xpath = _xbrl_path(store, xkey) if xkey in have_xbrl else None
                if xpath is not None and xpath.exists():
                    xcontent, x_at = xpath.read_bytes(), file_fetched_at(xpath)
                else:
                    try:
                        xr = fetch_raw(store, fetcher, SRC_PIT_XBRL, xkey, xurl, "xml")
                    except FetchError as exc:
                        set_progress(store, SRC_PIT_XBRL, xkey, "error", None, error=str(exc))
                        failed += 1
                        continue
                    xcontent, x_at = xr.content, xr.fetched_at
                    set_progress(store, SRC_PIT_XBRL, xkey, "done", None, [str(xr.path)],
                                 xr.fetched_at)
                    have_xbrl.add(xkey)
                try:
                    events = pit_gg_events(item, parse_pit_xbrl(xcontent), x_at, resolver)
                    n_win += store.upsert_events(events)
                except (*PARSE_ERRORS, etree.XMLSyntaxError):
                    log.exception("pit xbrl parse failed %s", xkey)
                    failed += 1
            status = "error" if failed else window_status(w_end)
            set_progress(store, SRC_PIT_GG, key, status, n_win, [str(raw.path)], raw.fetched_at,
                         f"{failed} xbrl failures" if failed else None)
            total += n_win
            log.info("%s %s: %d events (%d failed)", SRC_PIT_GG, key, n_win, failed)
    return total


def _xbrl_path(store: LockedStore, key: str) -> Path | None:
    rows = store.execute("SELECT raw_paths FROM fil_progress WHERE source = ? AND key = ?",
                         [SRC_PIT_XBRL, key])
    if not rows:
        return None
    paths = json.loads(rows[0][0] or "[]")
    return Path(paths[0]) if paths else None


# -- re-parse from raw files ----------------------------------------------------------------

def reparse(store: LockedStore, resolver: Resolver, sources: Iterable[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for source in sources:
        if source in SIMPLE_SOURCES:
            parser = SIMPLE_SOURCES[source][1]
            n = 0
            for path in raw_files(source, "*.json"):
                n += store.upsert_events(parser(path.read_bytes(), file_fetched_at(path),
                                                resolver))
            out[source] = n
        elif source == SRC_PIT_GG:
            xbrl_index = {p.stem: p for p in raw_files(SRC_PIT_XBRL, "*.xml")}
            n = 0
            for path in raw_files(SRC_PIT_GG, "*.json"):
                for item in _rows(path.read_bytes()):
                    xp = xbrl_index.get(xbrl_key(item))
                    if xp is None:
                        continue
                    n += store.upsert_events(pit_gg_events(
                        item, parse_pit_xbrl(xp.read_bytes()), file_fetched_at(xp), resolver))
            out[source] = n
    return out


def daily(store: LockedStore, fetcher: FilingsFetcher, resolver: Resolver, days: int = 7) -> int:
    from datetime import timedelta

    end = now_ist().date()
    start = end - timedelta(days=days)
    total = collect_pit_gg(store, fetcher, resolver, start, end)
    for source in (SRC_SAST29, SRC_SAST31):
        total += collect_simple(store, fetcher, resolver, source, start, end)
    return total
