# Workstream status: filings

Owner: the filings workstream. Contracts: docs/ARCHITECTURE.md. Code:
`src/alphaprint/engine/filings/`, tests: `tests/engine/filings/` (126 unit tests on recorded samples in
`tests/fixtures/engine/filings/`, no network). Dev store: `data/dev/filings.duckdb`.

## What works

| Source | Event type(s) | `source` | From | Notes |
|---|---|---|---|---|
| NSE PIT (legacy JSON) | `insider_trade` | `nse_pit` | 2020-01 .. 2026-04 | NSE stopped filling this list in late April 2026 |
| NSE PIT (new XBRL system) | `insider_trade` | `nse_pit_gg` | 2026-05-03 .. | one list call per week, one XBRL file per filing |
| NSE SAST Reg 29 | `sast_disclosure` | `nse_sast29` | 2020-01 .. | |
| NSE SAST Reg 31(1)/(2) | `pledge` | `nse_sast31` | 2020-01 .. | creation / release / invocation |
| BSE corporate announcements | `announcement` (every one), plus `preferential_allotment`, `auditor_resignation`, `rating_action` | `bse_ann` | 2020-01 .. | exact dissemination time |
| BSE attachments (pdfplumber) | enriches the above | (`fil_pdf` table) | as announcements arrive | allottees, auditor names, rating details, text-less allotments |
| CRISIL rating rationales | `rating_action` | `crisil` | 2020-01 .. | listed issuers only become events; all rows kept in `fil_crisil_rationales` |
| SEBI orders (RSS + listing) | `sebi_order` | `sebi_orders` | 2020-01 .. | linked to an ISIN when the title names a listed company |

Every download is kept under `data/raw/<source>/YYYY/MM/DD/` and logged in `fetch_log`; every
parser re-runs from those files (`reparse`). Backfills are resumable per window (`fil_progress`).

## How to run

```bash
export ALPHAPRINT_STORE=data/dev/filings.duckdb
uv run alphaprint engine filings refdata                       # BSE scrip master + NSE equity list
uv run alphaprint engine filings backfill --start 2020-01-01   # all sources, resumable; -s <source> to pick
uv run alphaprint engine filings pdfs --limit 500              # parse pending BSE attachments
uv run alphaprint engine filings daily                         # last few days of everything + SEBI RSS
uv run alphaprint engine filings daily -s crisil -s sebi       # only some hosts (nse, bse_ann, crisil, sebi)
uv run alphaprint engine filings reparse -s bse_ann --clean    # rebuild from raw files after a parser fix
uv run alphaprint engine filings status --store <snapshot>     # coverage by source/type/year + progress
```

Backfill sources: `nse_sast29 nse_sast31 nse_pit nse_pit_gg bse_ann bse_pdf crisil sebi`.
Sources on different hosts run in parallel threads; sources on one host run in sequence, so each
host sees the core Fetcher's pace (NSE 3 s, BSE 2 s, SEBI 2 s, CRISIL 2 s).

`daily` is meant for the evening (after ~21:00 IST) and again before the open; it re-fetches the
last 7 days of NSE lists, the last 2 days of BSE announcements, this month of CRISIL, the SEBI RSS
feed and SEBI listing pages until it reaches orders it already has, then up to 300 attachments
per PDF purpose. Windows that end in the last 1–3 days stay `partial` and are fetched again.

## Endpoints

- NSE (needs a warmed session; the site now also serves from `www.nseindia.in`):
  - `https://www.nseindia.com/api/corporates-pit?index=equities|sme&from_date=DD-MM-YYYY&to_date=…`
  - `https://www.nseindia.com/api/corporates-pit-gg?index=…&from_date=…&to_date=…` → each item's
    `xmlFileName` on `nsearchives.nseindia.in/corporate/xbrl/IT_*_WebXMLFile_*.xml` (PIT V2.0 XBRL,
    one `DisclosureN` context per trade).
  - `https://www.nseindia.com/api/corporate-sast-reg29?index=…&from_date=…&to_date=…`
  - `https://www.nseindia.com/api/corporate-pledgedata-sast3132?index=…&from_date=…&to_date=…`
  - `https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv` (+ SME list) for symbol ↔ ISIN.
- BSE (`Origin`/`Referer` https://www.bseindia.com):
  - `https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=N&strCat=-1&strPrevDate=YYYYMMDD&strToDate=YYYYMMDD&strScrip=&strSearch=P&strType=C&subcategory=-1`
    (50 rows a page; `Table1[0].ROWCNT` = the day's total; 600–1,200 a day).
  - Attachments: `https://www.bseindia.com/xml-data/corpfiling/AttachHis/<ATTACHMENTNAME>` when
    `PDFFLAG` = 1, else `/AttachLive/`.
  - Scrip master: `https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w?segment=Equity&status=Active|Suspended|Delisted`.
- CRISIL: `https://www.crisilratings.com/content/crisilratings/en/home/our-business/ratings/rating-rationale/_jcr_content/wrapper_100_par/ratingresultlisting.results.json?cmd=RR&start=<from>&limit=<to>&filters={"fromDate":"MM/DD/YYYY","toDate":"MM/DD/YYYY"}`
  — `start`/`limit` are slice bounds (rows `[start, limit)`), not offset and page size.
  Rationale HTML: `https://www.crisilratings.com/mnt/winshare/Ratings/RatingList/RatingDocs/<ratingFileName>`.
- SEBI: RSS `https://www.sebi.gov.in/sebirss.xml`; listing `POST
  https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp` with `sid=2&ssid=9&smid=<sub>`
  and `next=n&doDirect=<page index>` (25 rows a page, newest first). Sub-sections read: 2 WTM/
  Chairperson, 3 and 146 settlement, 6 adjudication (AO), 7 and 77 courts, 133 ED/CGM, 138 Reg 30A,
  1 SAT (the SEBI site's SAT section ends in 2015).

## Point-in-time rules per source

| Source | `first_public_at` | `pit_estimated` |
|---|---|---|
| `nse_pit` | NSE broadcast time (`date`, minute precision) | False |
| `nse_pit_gg` | `broadcastDateTime` (second precision) | False |
| `nse_sast29` | `timestamp` (broadcast, minute) | False |
| `nse_sast31` | `broadcastdate` (second) | False |
| `bse_ann` (and its finer events) | `DissemDT` (BSE dissemination, ms); else `News_submission_dt`, else `DT_TM` | False |
| `crisil` | date only: the fetch time if we saw it on the rating day, else 23:59:59 IST of the rating day | True for backfill |
| `sebi_orders` | date only, same rule as CRISIL (listing date / RSS date) | True for backfill |

The end-of-day rule means a backfilled CRISIL or SEBI item trades at the next day's open at the
earliest. Risk: if CRISIL or SEBI posted an item a day after the date they show, the estimate is
early by up to a day; no evidence of that was seen, and the daily run's live fetch times will
show it. `event_date` is the trade date (PIT `txn_to`, SAST/pledge event date), the rating date,
the order date, or the BSE dissemination date.

## Payload notes

- `insider_trade`: vocabulary per ARCHITECTURE; `pre_pct`/`post_pct` in percent (the XBRL feed's
  fractions are multiplied by 100); also `pre_shares`, `post_shares`, `security_type` (equity,
  warrants, derivatives — filter on it), `regulation` (7(2) or 7(3)), `trade_exchange`,
  `intimated_on`, `filing_id`, and for the XBRL feed `submission` (Original/Revision) and
  `revision_of` (the earlier filing's id; both rows are kept). `Employees/Designated Employees`
  maps to `designated_person`. Pledge rows (`txn_type` pledge/pledge_release/pledge_invoke) have
  `mode` = `other`.
- `sast_disclosure`: `pre_pct` is derived (`post − acquired` or `post + sold`); `post_pct` falls
  back to the diluted column when NSE prints 0 in the share column; `is_promoter`, `mode` as
  published, `change_pct`, share counts, `regulation` (29(1)/29(2)).
- `pledge`: `shares` = shares in the event; `pct_of_capital` = the event as % of capital;
  `pct_of_promoter_holding` = event shares / promoter's shares; encumbered before/after, lender
  (`counterparty`), `encumbrance_type` (pledge / others / NDU).
- `preferential_allotment`: `stage`, `instrument` (`equity`/`warrant`), `shares`, `price` (from
  text or the attachment), `allottees` `[{name, category, shares?, category_inferred?}]`,
  `allottees_source` (`pending_pdf`, `pdf_table`, `pdf_text`, `pdf_none`, `none`),
  `promoter_participation` (True/False from allottees; None when unknown), `classified_from`
  (`announcement_text` or `attachment`). Category comes from the PDF's category column or
  section rows; without one, a name followed within ~110 characters by "promoter" is
  `promoter`, otherwise `non_promoter` with `category_inferred: true`.
- `rating_action`: `agency`, `action` (vocabulary), `new_rating` (e.g. `CRISIL BBB+`,
  `ICRA AA+`, `CARE D`), `old_rating` and `notches` (positive = downgrade) when the text says
  "from X to Y", `ratings` (all tokens), `actions` (all matched), `issuer_not_cooperating`,
  `outlook`, `rating_source` (`crisil_listing`, `bse_announcement_text`, `bse_announcement_pdf`).
  Priority when several apply: default > issuer_not_cooperating > downgrade > watch_negative >
  upgrade > watch_positive > reaffirm > new > withdrawn. A D rating is `default` even when also
  INC. BSE `Credit Rating` notices whose text and PDF give no action stay `announcement`s
  (`classified_as: ["rating_notice"]`).
- `sebi_order`: `title`, `order_type` (interim, confirmatory, settlement, adjudication,
  exemption, revocation, final, sat, court, order, other), `section`, `matter`, `respondents`,
  `companies`, `linked_entity`, `url`.
- `announcement`: `category`, `subcategory`, `subject`, `headline`, `more` (≤4,000 chars),
  `attachment_url`, `bse_code`, `bse_symbol`, `company`, `critical`, `classified_as`, `raw`.

## Decisions

- **Announcements are a full mirror.** Every BSE announcement is an `announcement` event; when
  the rules recognise it, a finer event (same natural key, different type) is added and the
  announcement's `classified_as` names it. Signals that read finer types never double count.
- **Symbols.** `symbol` is always the NSE symbol (current EQUITY_L mapping) or None; `isin`
  comes from the filing (XBRL) or the BSE master. A BSE scrip with neither gets
  `symbol = "BSE:<code>"` so the event stays addressable; it is clearly not an NSE symbol.
- **Name matching** (CRISIL, SEBI) is exact on a normalised name (case, punctuation,
  Ltd/Limited, "&"/"and"; "Private" kept so private companies never match a listed namesake).
  CRISIL rows about another entity (securitisation trusts listed under the originator) are not
  mapped.
- **Equities + SME.** NSE lists are fetched for both indexes; overlapping rows dedupe on the
  natural key (`did`, `appId|context`, `application_no|acquirer|type`, `seqId`).
- **Ratings source.** CRISIL is the only agency with a clean public listing. Its listing keeps
  only each issuer's latest rationale, so CRISIL history is survivorship-biased (complete from
  today forward). The complete 2020+ history for listed companies, all agencies, comes from BSE
  `Credit Rating` announcements (exact timestamps) plus their PDFs.
- **PDFs** are parsed only where text is not enough (four purposes in `pdfs.py`), cached in
  `fil_pdf`, and folded in again on every re-parse. Attachments average ~1.2 MB (EGM notices
  10+ MB), so the PDF itself is kept (`data/raw/bse_pdf/`) only for preferential filings and
  attachments that yielded a result; for the rest the extracted text is kept gzipped
  (`data/raw/bse_pdf_text/`). Non-preferential attachments over 8 MB (BSE's `Fld_Attachsize`)
  are skipped (`status = 'skipped'`). Postal-ballot notices are not scanned for preferential
  issues (a sample of 8 had none).
- **Backfill order.** BSE announcements run newest first, so recent years fill first; the
  attachment thread parses what has landed, newest first, alongside (attachments are on
  `www.bseindia.com`, announcements on `api.bseindia.com`).

## Coverage by year

Backfill started 2026-12-25 ~12:00 IST (`data/dev/logs/filings_backfill_4.log`). Expected run
times at the polite pace: NSE legacy PIT ~35 min, NSE XBRL PIT ~4 h (one file per filing since
May 2026), BSE announcements ~14 h (≈25 pages a day back to 2020), attachments ~1–2 days
(continues after the announcements finish, until the queue is empty). SAST, pledges, CRISIL
and SEBI finished in the first hour.

Mid-run snapshot (2026-12-25 12:10 IST), events by `first_public_at` year:

| Source / type | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| `nse_sast29` sast_disclosure | 5,034 | 4,855 | 4,293 | 4,743 | 4,825 | 5,536 | 5,925 |
| `nse_sast31` pledge | 3,923 | 3,283 | 2,242 | 1,471 | 964 | 723 | 827 |
| `sebi_orders` sebi_order (linked to ISIN) | 1,101 (431) | 1,442 (514) | 1,592 (492) | 1,870 (238) | 632 (169) | 602 (150) | 539 (113) |
| `crisil` rating_action (listed issuers) | 78 | 38 | 61 | 59 | 43 | 160 | 642+ |

ISIN coverage: 92–99% of SAST and pledge events (older years lower: renamed symbols). The
final table (all sources) replaces this one when the backfill completes.

## Known gaps

- NSE PIT: the legacy list thins out in April 2026 and the new system starts 3 May 2026; a few
  late-April filings may be missing. InvIT/REIT PIT lists are not collected (equities and SME
  are).
- NSE symbol ↔ ISIN uses today's EQUITY_L, so a symbol renamed since a filing does not resolve
  to an ISIN for the legacy PIT, SAST and pledge feeds (they carry no ISIN); the symbol is kept.
- PIT 7(2) disclosures filed only at BSE are not collected (BSE has them only as PDFs).
- Preferential: allottee extraction is best effort (tables with a name column, or sentences like
  "the name of the allottee is …"); scanned PDFs yield nothing. Board-meeting *intimations*
  ("to consider a preferential issue") are not a stage; they stay announcements with
  `classified_as: ["preferential:board_meeting_intimation"]`. Exchange in-principle approvals
  appear only when the company files them.
- Ratings: ICRA's site serves a bot-protection script (not bypassed); CARE and India Ratings
  have no public rationale listing that could be found. Their actions reach the store through
  BSE announcements only. CRISIL history before 2026 is partial (latest rationale per issuer).
- SEBI orders link to an ISIN only when the title names a listed company exactly; orders that
  name only people, or describe "certain entities in the scrip of X" in the PDF, stay unlinked.
  Order PDFs are not downloaded. SEBI's own listing thins out from 2024: adjudication (AO)
  orders fall from ~1,100 a year (2021–23) to ~260, WTM orders from ~300 to ~100; the pages are
  contiguous by date, so this is the source, not a paging gap.
- Auditor names often sit in a scanned letter; `auditor_name` is then `unknown`.

## Skipped sources

- ICRA rationale listing (bot-protection challenge script), CARE and India Ratings listings
  (not found), NCLT/eCourts (CAPTCHA; out of scope here).

## Requests to coordinator

1. `alphaprint.core.http.Fetcher.post(url, data, headers=None, referer=None)` with the same pacing
   and retries; `filings.common.FilingsFetcher` adds it by subclassing until then.
2. Add `nseindia.in`, `www.nseindia.in`, `nsearchives.nseindia.in` (3 s), `www.crisilratings.com`
   (2 s) to `DEFAULT_INTERVALS`, and treat `nseindia.in` like `nseindia.com` for warming.
   `_host_key` maps hosts only through the module-level dict, so per-instance intervals work only
   for exact host names.
3. duckdb 2.0.1: `Store.last_fetch` / `counts` / `trading_days` use `fetchone()`, which leaves a
   result open and makes the next write fail (see the signals note). Filings drains with
   `SELECT 1` after `last_fetch`.
4. When merging stores: filings owns the tables `fil_progress`, `fil_bse_scrips`,
   `fil_nse_equity`, `fil_crisil_rationales`, `fil_pdf`; `events` rows from sources `nse_pit`,
   `nse_pit_gg`, `nse_sast29`, `nse_sast31`, `bse_ann`, `crisil`, `sebi_orders`.
