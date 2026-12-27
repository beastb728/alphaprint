# Workstream status: filings

Owner: the filings workstream. Contracts: docs/ARCHITECTURE.md. Code:
`src/alphaprint/engine/filings/`, tests: `tests/engine/filings/` (133 unit tests on recorded samples in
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
per PDF purpose. Windows that end in the last 1–3 days stay `partial` and are fetched again. The
attachment step also works through the old 2020+ backlog (see Coverage by year).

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
- **Network failures.** A request that fails without an HTTP status (all of core's tries timed
  out) is tried once more on a fresh HTTP session after 30 s (`common.request`); this is what
  recovers a run after a laptop sleep. A BSE day that still fails is marked `error` and retried
  at the end of the same run, and again by the next run. An attachment that fails on the
  network stays queued instead of being marked failed.
- **Backfill order.** BSE announcements run newest first, so recent years fill first; the
  attachment thread parses what has landed, newest first, alongside (attachments are on
  `www.bseindia.com`, announcements on `api.bseindia.com`).

## Coverage by year

Backfill started 2026-12-25 ~12:00 IST (`data/dev/logs/filings_backfill_4.log`). SAST,
pledges, CRISIL and SEBI finished in the first hour; NSE legacy and XBRL PIT within ~5 h. That
run was stopped from outside (SIGTERM, 2026-12-26 09:57 IST) with BSE announcements back to
2021-08-07. Run 5 (`filings_backfill_5.log`, under the `alphaprint` package) reached 2020-08-14,
then hung when the laptop slept 13:22–19:58 IST: its pooled connections were dead, every request
timed out, and it marked 2020-08-10..13 `error`. Run 6 (`filings_backfill_6.log`, from 20:06 IST)
re-fetched those days and finished BSE announcements back to 2020-01-01 at 21:58 IST. Its
attachment thread died at 20:09 on a DuckDB out-of-memory error (fixed by the thread cap below).
After a clean `reparse` of every source, run 7 (`filings_backfill_7.log`, `-s bse_pdf`) started
on the remaining ~28,000 queued attachments, almost all preferential candidates. At 22:53 IST
systemd-oomd killed it, together with the Claude app's scope, because memory pressure on
`user@1000.service` stayed above 50% for 20 s. Run 8 died at once on its own 2 GB cap: pdfplumber
kept every page of a 27 MB preferential filing in memory (~2.2 GB). With pages closed after
parsing, run 9 (`filings_backfill_9.log`, 23:56–01:33 IST, stopped by a shutdown) handled 2,558
attachments at ~0.85 GB, and run 10 (`filings_backfill_10.log`, 09:35–10:06 IST on 27 Dec)
another 960 (800 candidates, 160 preferential filings). Run 10 was then stopped at a batch boundary and is not restarted: the laptop is
shut down often, and while a backfill holds the store the evening paper-trading run skips (the
21:30 timer and `alphaprint daily run` check `pgrep -f "filings backfill"`).

**The attachment backlog is drained by the daily routine.** At the stop, 24,426 attachments were
still queued: 24,402 preferential candidates and 24 preferential filings found by the last batch.
`engine filings daily` parses up to 300 per purpose each evening (`--pdf-limit`). Allotment-type
filings go first, newest first within each tier. New filings add roughly 10 candidates a day, so
the old queue takes about 85 weekday runs (into April 2027) and adds 10–15 minutes to each run.
Run `engine filings pdfs` by hand to go faster when the store is free.

Memory, for long runs:

- **DuckDB caps.** DuckDB defaults to 80% of RAM and one thread per core (12 here). Each thread
  holds its own blocks of large announcement payloads, so the attachment queue query ran out of
  1 GB with 12 threads. It fits in 1 GB with 4 threads and in 512 MB with 2 (process peak
  ~0.8 GB; a 200-attachment batch rebuild too). The defaults are 1 GB and 4 threads;
  `ALPHAPRINT_FILINGS_DUCKDB_MEMORY` and `ALPHAPRINT_FILINGS_DUCKDB_THREADS` lower them.
- **systemd-oomd.** oomd acts on pressure across the whole user slice and kills the leaf cgroups
  with the most reclaim activity first. A `MemoryHigh` throttle makes the scope reclaim
  constantly, so it is left out. `ManagedOOMPreference=avoid` does not help here: oomd ignores it
  on cgroups not owned by root, which every `systemd-run --user` scope is. A smaller working set
  is the only protection; a killed run resumes from `fil_progress` and `fil_pdf`.

```bash
systemd-run --user --scope --unit=alphaprint-filings-backfill-$(date +%m%d%H%M) \
  -p MemoryMax=2G -p MemorySwapMax=512M -- \
  env ALPHAPRINT_STORE=data/dev/filings.duckdb \
      ALPHAPRINT_FILINGS_DUCKDB_MEMORY=512MB ALPHAPRINT_FILINGS_DUCKDB_THREADS=2 \
  uv run alphaprint engine filings backfill --start 2020-01-01 -s bse_pdf \
  > data/dev/logs/filings_backfill_N.log 2>&1
```

Coverage after the clean reparse (2026-12-26 22:25 IST), events by `first_public_at` year (IST),
with the share that carries an ISIN. Preferential allotments grow as the daily routine works through the
remaining candidate attachments (13,478 after run 10).

| Source / type | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 | Total | ISIN |
|---|---|---|---|---|---|---|---|---|---|
| `nse_pit` insider_trade | 30,667 | 34,325 | 19,280 | 18,817 | 16,991 | 13,605 | 4,458 | 138,143 | 95% |
| `nse_pit_gg` insider_trade | – | – | – | – | – | – | 10,717 | 10,717 | 100% |
| `nse_sast29` sast_disclosure | 5,034 | 4,855 | 4,293 | 4,743 | 4,825 | 5,536 | 5,925 | 35,211 | 96% |
| `nse_sast31` pledge | 3,923 | 3,283 | 2,242 | 1,471 | 964 | 723 | 827 | 13,433 | 94% |
| `bse_ann` announcement | 278,976 | 286,680 | 298,182 | 310,175 | 343,329 | 330,436 | 338,018 | 2,185,796 | 99% |
| `bse_ann` preferential_allotment | 494 | 788 | 973 | 1,702 | 2,998 | 2,970 | 3,075 | 13,000 | 100% |
| `bse_ann` auditor_resignation | 241 | 274 | 251 | 359 | 528 | 387 | 446 | 2,486 | 100% |
| `bse_ann` rating_action | 1,042 | 1,425 | 1,427 | 1,832 | 2,133 | 2,555 | 2,990 | 13,404 | 97% |
| `crisil` rating_action | 70 | 36 | 61 | 59 | 43 | 141 | 847 | 1,257 | 100% |
| `sebi_orders` sebi_order | 1,101 | 1,442 | 1,592 | 1,870 | 632 | 602 | 539 | 8,140 | 27% |

- BSE announcements run from 2020-01-01 02:29 to 2026-12-26 17:58 IST. Every day from 2020-01-01
  is `done` in `fil_progress` except the last one or two, which stay `partial` for `daily`.
- Preferential stages: allotment 4,530 (2,846 with named allottees), shareholder approval 2,777,
  board approval 2,758, EGM notice 1,690, in-principle 1,245. 6,667 were recognised from the
  attachment, 6,333 from the announcement text.
- Rating actions (BSE and CRISIL together): reaffirm 6,718, new 2,678, upgrade 2,293, downgrade
  1,157, issuer not cooperating 897, withdrawn 380, default 306, watch negative 157, watch
  positive 75.
- SEBI's listing pages also returned 362 orders from 2007–2019 (the page that crosses the start
  date and one more); they are kept. Most orders name only people, hence 27% with an ISIN.
- NSE symbol-only feeds (legacy PIT, SAST, pledges) miss an ISIN mainly for symbols renamed since
  the filing.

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

Landed in core and used by filings: `Fetcher.post`, NSE `.in` hosts and CRISIL in
`DEFAULT_INTERVALS`, `nseindia.in` warming, warm-up inside the retry loop, and draining
`fetchone()` results in `Store`. The filings `Fetcher` subclass and the `SELECT 1` drain are gone.

1. When merging stores: filings owns the tables `fil_progress`, `fil_bse_scrips`,
   `fil_nse_equity`, `fil_crisil_rationales`, `fil_pdf`; `events` rows from sources `nse_pit`,
   `nse_pit_gg`, `nse_sast29`, `nse_sast31`, `bse_ann`, `crisil`, `sebi_orders`.
2. `Fetcher`: after a network failure (no HTTP status), drop the session and open a new one
   before the next try. After a laptop sleep, every retry on the old session timed out.
   Filings does this itself in `common.renew_session`, which replaces the private `_session`.
