# Workstream status: market-data

Owner: the market-data workstream. Contracts: docs/ARCHITECTURE.md.
Code: `src/alphaprint/engine/market/` · tests: `tests/engine/market/` · fixtures:
`tests/fixtures/engine/market/` · dev store: `data/dev/market.duckdb`.

## What works

| Piece | Module | Output |
|---|---|---|
| NSE EOD prices, both bhavcopy formats, merged with delivery | `prices.py` | `prices_daily` |
| Securities master (mainboard + SME lists, delisted ISINs from prices), symbol history, symbol and name changes | `securities.py` | `securities`, `symbol_history`, `mkt_symbol_changes`, `mkt_name_changes` |
| Corporate actions with `adj_factor` (splits, consolidations, bonuses, rights), dividends, buybacks, demergers | `corpactions.py` | `corporate_actions` |
| Bulk and block deals, 2020+ history and live daily files | `deals.py` | `bulk_deal`, `block_deal` events |
| Surveillance lists: ST-ASM, LT-ASM (2020+), ESM (mid-2023+) from circular lists to Jan 2024 then the daily REG_IND file; GSM from circular stage moves (2020-23) and REG_IND (2024+); live API snapshots | `surveillance.py` | `mkt_surveillance_snapshot(_log)`, `mkt_surveillance_changes`, `surveillance_change` events |
| IPO calendar and anchor books (mainboard + SME, 2022+), investors categorised fpi / mf / insurance / other | `ipo.py` | `mkt_ipo`, `ipo_anchor` events |
| Index bars `NIFTY 50`, `NIFTY 500`, `NIFTY MIDCAP 150`, `NIFTY SMLCAP 250` (NSE's own names) | `indices.py` | `prices_daily` rows, `series='IDX'`, no ISIN |
| Shares outstanding and market cap, first session of each month from Jan 2020 (+ daily); `source` says how each row was made | `mcap.py` | `mkt_market_cap` |
| NSE trading holidays (current year) | `calendar.py` | `mkt_holidays` |
| Coverage report | `report.py` | `alphaprint engine market status` |

All parsers re-run from raw files (`reparse`), all downloads are kept under
`data/raw/<source>/YYYY/MM/DD/` and logged in `fetch_log`.

## How to run

```bash
export ALPHAPRINT_STORE=data/dev/market.duckdb
uv run alphaprint engine market backfill --start 2020-01-01 --end 2026-12-24          # everything
uv run alphaprint engine market backfill --source prices --start 2020-01-01           # one source
uv run alphaprint engine market daily            # after 21:00 IST; re-checks the last 7 days
uv run alphaprint engine market reparse --source surveillance    # rebuild from raw, no network
uv run alphaprint engine market ipo-ocr          # OCR scanned anchor PDFs from the raw cache
uv run alphaprint engine market finalize         # after a backfill: delisted ISINs, CA links, ISINs
uv run alphaprint engine market status           # coverage by year
uv run pytest tests/engine/market && uv run ruff check src/alphaprint/engine/market tests/engine/market
```

Sources for `--source`: `securities, prices, corporate_actions, deals, surveillance, ipo,
indices, mcap` (`mcap` samples dates from loaded prices, so run it after `prices`).
Backfill is resumable: a key logged `ok` (or `missing`, i.e. 404, more than a week ago) in
`fetch_log` is not fetched again, and a raw file already on disk is parsed instead of
downloaded. Two backfill processes can run side by side: `common.shared_pace` holds a per-host
file lock (`data/dev/locks/`) so all of this workstream's processes together stay at one
request per 3 s per NSE host.

## Sources and URL patterns

| Data | URL | Notes |
|---|---|---|
| Bhavcopy, old format (to 5 Jul 2024) | `https://nsearchives.nseindia.com/content/historical/EQUITIES/{YYYY}/{MON}/cm{DD}{MON}{YYYY}bhav.csv.zip` | verified 2020-01-01 to 2024-07-05; 404 from 8 Jul 2024 |
| Bhavcopy, UDiFF (from 8 Jul 2024) | `https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{YYYYMMDD}_F_0000.csv.zip` | 404 for 2020 dates; filter `Sgmt=CM`, `FinInstrmTp=STK` |
| Delivery | `https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{DDMMYYYY}.csv` | available from 2020; no ISIN; turnover in lakhs |
| Mainboard list | `https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv` | current only |
| SME list | `https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv` | current only, 2-digit years |
| Symbol / name changes | `https://nsearchives.nseindia.com/content/equities/symbolchange.csv`, `.../namechange.csv` | full history |
| Corporate actions | `https://www.nseindia.com/api/corporates-corporateActions?index={equities\|sme}&from_date=DD-MM-YYYY&to_date=DD-MM-YYYY` | monthly chunks; SME rows carry a scrip code in `isin` (resolved by symbol) |
| Bulk / block deal history | `https://www.nseindia.com/api/historicalOR/bulk-block-short-deals?optionType={bulk_deals\|block_deals}&from=DD-MM-YYYY&to=DD-MM-YYYY&csv=true` | the JSON form stops at 70 rows; the `csv=true` form is complete |
| Bulk / block deals live | `https://nsearchives.nseindia.com/content/equities/{bulk\|block}.csv` | today only |
| Surveillance circular listing | `https://www.nseindia.com/api/circulars?fromDate=DD-MM-YYYY&toDate=DD-MM-YYYY&dept=SURV` | links point at `nsearchives.nseindia.in`; rewritten to `.com` |
| Surveillance circulars | `https://nsearchives.nseindia.com/content/circulars/SURV{n}.zip` | xlsx annexure with a "Consolidated" sheet = full list with stages, `w.e.f.` date in titles |
| Regulatory indicators | `https://nsearchives.nseindia.com/content/cm/REG_IND{DDMMYY}.csv` (also `REG1_IND`, wider) | from late Jan 2024 (404 on 15 Jan 2024, present 1 Feb 2024); `100` = not on list, else stage |
| Live lists | `https://www.nseindia.com/api/report{ASM\|GSM\|ESM}` | lists in force for the current session |
| IPO list | `https://www.nseindia.com/api/public-past-issues` | every issue since 2012, Equity / SME / DEBT / InvIT / REIT |
| IPO detail | `https://www.nseindia.com/api/ipo-detail?symbol={SYM}&series={EQ\|SME}` | issue size text, anchor portion, document links |
| Anchor allocation report | `https://nsearchives.nseindia.com/content/ipo/ANCHOR_{SYM}.zip` | PDF letter to the exchanges; text or scanned |
| GSM stage moves / relaxations (history) | `SURV{n}.pdf` ("List of Securities moving to Stage N of GSM"), `SURV{n}.zip` ("GSM - Periodic relaxation") | 2020 to Jan 2024 only; later GSM comes from REG_IND |
| Index history | `https://www.nseindia.com/api/historicalOR/indicesHistory?indexType={NAME}&from=DD-MM-YYYY&to=DD-MM-YYYY` | monthly (JSON caps at 70 rows); turnover in crore |
| Market cap | `https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR{DDMMYY}.zip`, member `MCAP{DDMMYYYY}.csv` | "Issue Size" = shares issued; from Feb 2024 |
| Market cap, 2019-12 to 2024-03 | `https://nsearchives.nseindia.com/web/sites/default/files/inline-files/MCAP*.xlsx` (10 files, names in `mcap.LIST_FILES`), listed on NSE's "market capitalisation all companies" page | mainboard only; market cap per symbol each 31 Dec and 31 Mar (rupees to Dec 2019, lakhs after) |
| Holidays | `https://www.nseindia.com/api/holiday-master?type=trading` | current calendar year only |

Universe: every equity-like series is kept, delisted stocks included (the bhavcopy of each
date lists what traded that day). Kept: EQ, BE, BZ, BL, BT, SM, ST, SZ, SO, IL, IT, RL, IV,
RR, partly paid (IN9 ISINs, series E1.., X1..) and any series carrying an equity-share ISIN
(`INE....01...`, e.g. the T+0 settlement series `T0`). Dropped: gold bonds (GB), G-secs
(GS), T-bills (TB), NCD/bond series (N*, Y*, Z*, AJ...), preference shares (P1).

Order for a fresh store: `backfill` (all sources; `mcap` last), then `ipo-ocr` (if tesseract
is installed), then `finalize`. `daily` runs everything for the last 7 days plus live files.

## Point-in-time rules per source

| Event / table | first_public_at | pit_estimated |
|---|---|---|
| bulk_deal, block_deal (history) | trade date 21:00 IST (NSE disseminates by then) | true |
| bulk_deal, block_deal (live fetch) | fetch time when fetched before 21:00 on the trade date, else 21:00 | false / true |
| surveillance_change from circulars (asm_st / asm_lt / esm to Jan 2024; gsm moves to Jan 2024) | newest file time inside the circular zip (IST, ~16:30-19:15) + 30 min; a PDF's HTTP Last-Modified; else circular date 20:00 | true (zip times) / false (Last-Modified) |
| surveillance_change from REG_IND (all lists, from late Jan 2024) | the file's HTTP Last-Modified (19:05-20:00 IST on the file date), else file date 20:00 | false / true |
| ipo_anchor | newest file time inside the anchor zip + 30 min (the evening before the issue opens), else the weekday before the issue opens at 21:00 | true |
| corporate_actions.first_public_at | SME feed's broadcast date 20:00; mainboard has none: ex-date minus one day 20:00 (record-date notices are due at least 7 working days ahead, so this is late, not early) | n/a |

`effective_date` (surveillance): the `w.e.f.` date in the circular; for REG_IND the next
session after the file date (bars, then weekdays minus `mkt_holidays`). The live API lists
match the previous evening's REG_IND file exactly, which confirms that reading. Upserts keep
the earliest `first_public_at` ever seen, so a live sighting beats the history estimate.

## Decisions

- **Delivery for trade-for-trade series** (BE, BZ, ST...) is published as `-`; it stays NULL
  rather than being set to 100%.
- **Turnover** is stored in rupees for both formats (delivery file lakhs x 1e5).
- **Weekend special sessions** (Budget-day Saturdays, Muhurat trading, DR drills: 2020-02-01,
  2020-11-14, 2023-11-12, 2024-01-20, 2024-05-18, 2025-02-01, 2026-02-01, 2026-11-08) are
  loaded too: the price loop adds every weekend date that has index bars.
- **File quirks handled**: the 8 Aug 2022 delivery file is an .xlsx served as .csv; the
  republished 13 Jul 2020 bhavcopy writes dates as `13-Jul-20`. Each daily file is parsed on
  its own, so one malformed file never drops the other.
- **Holidays**: the bhavcopy URL returns 404, but the delivery URL returns the previous
  session's file under the holiday's name. Rows are kept only when their own date equals the
  requested date, so nothing is loaded for a holiday (logged `ok`, 0 rows).
- **ISIN changes at splits.** NSE issues a new ISIN at most face-value splits, so pre-split bars
  carry the old ISIN. `Store.prices(adjusted=True)` joins actions on ISIN, so
  `corpactions.link_isins` copies every action with an `adj_factor` onto each older ISIN that
  traded under the same symbol before the ex-date. The securities table therefore also holds
  retired ISINs (with `delisted_on` = their last bar), not only delisted companies.
- **adj_factor**: split/consolidation `new FV / old FV`; bonus `A:B` -> `B/(A+B)`; rights
  `TERP / cum close` once the cum-rights close is loaded (premium kept in `amount`);
  dividends, buybacks and demergers carry no factor (dividend amount in `amount`, rupees per
  share, same-day dividends summed). Demergers and capital reductions are `other` with the
  subject in `description`.
- **Surveillance events** come from one snapshot series per list, so they never double count:
  circular snapshots (2020 to late January 2024) and then REG_IND from its first file on
  (asm_st, asm_lt, esm); gsm is REG_IND only (plus circular changes before, see gaps). The two
  sources agree name for name where both exist (checked 14-24 Dec 2026: identical members on
  every day), so circulars are only fetched until 45 days after REG_IND starts
  (`keep_recent_circulars=True` to keep fetching them). Events in the first week of the
  REG_IND series (from 2024-01-24) carry `source_switch: true`. REG_IND lists only the
  securities tradable in that session, so GSM stage III/IV names (traded once a week) vanish
  between Mondays: a name missing from the file altogether keeps its last state for up to 10
  sessions (`carried = true` in the snapshot); a real exit needs the name present with flag
  100. REG_IND files for weekend special sessions are left out of the event series. The first snapshot of each series is a baseline (no entry events for
  names already listed). `gap_days` shows when snapshots were not consecutive. `asm_ibc` (ASM
  for companies under IBC) and `asm_ica` (companies under an Inter-Creditor Agreement; their
  circulars share the LT-ASM subject line) are kept in the snapshot table only (not in the
  event vocabulary). Surveillance events are a pure function of the stored snapshots and are
  rebuilt from scratch on every run (`rebuild_events`, deterministic ids). Over the Jan-Mar
  2024 overlap the two sources agree exactly for asm_st and asm_lt; circular ESM lists carry
  3-5 names REG_IND does not, which show up as flagged `source_switch` exits on 2024-01-24.
  Downward stage changes (`stage_direction: down`) are real events too (e.g. LT-ASM IV -> I).
- **Bulk/block events** are keyed `kind|date|symbol|client|side|qty|price` (+`#n` for exact
  duplicates in one file), so history and live copies merge. Payload: `client_name, side,
  quantity, price, value_inr, security_name, remarks, raw`; block deals add `regime`.
- **Block-deal rule change (December 2025).** SEBI's revised framework (circular of October
  2025, live at the exchanges from December 2025) raised the minimum block order to ₹25 crore
  (from ₹10 crore) and runs two price-banded windows. Block deals before and after are
  different regimes; `payload.regime` is `pre_dec2025` / `post_dec2025` with the cut at
  2025-12-01 (`deals.BLOCK_RULE_CHANGE`). Adjust if the exact go-live date matters.
- **IPO anchors**: lock-in from the allotment date, taken as two weekdays before listing (or
  issue close + 1 weekday while unlisted); `lockin_30_end` = allotment + 30 days,
  `lockin_90_end` = allotment + 90. Investor categories come from name rules (`category_rule`
  per investor; a category stated in the document wins). Payload adds `fpi_share`, `mf_share`,
  `insurance_share`, `anchor_shares`, `parse_coverage` (parsed / stated anchor shares) and
  `parse_method`: `table` (pdfplumber tables), `text` (clean text rows), `text_loose` (a
  scan's noisy OCR text layer), `ocr` (tesseract on an image-only PDF), each with
  `_truncated` or `_unchecked` appended. Rows are checked against the anchor total stated on
  the IPO page: exact repeats are dropped (letters repeat the mutual-fund rows in a
  scheme-wise table); if the total still overshoots by more than 5%, the leading rows whose
  running total lands nearest the stated book are kept (`_truncated`), else the parse is
  `_unchecked`. For OCR the share count is the number on the line closest to `pct x total`
  (or `pct x total` itself, flagged `shares_from_pct`); when the `%` column is unreadable, a
  line carrying the anchor price takes the last share-sized number before it. OCR text is
  cached by PDF sha256 in `data/derived/ocr/`. IPOs without an anchor book get no event (they stay in `mkt_ipo` with
  `anchor_parse = 'no_anchor'`); IPOs whose anchor file is gone (`missing`, early 2022) still
  get an event with the stated anchor size and lock-in dates but no investor list.

## Coverage by year

Dev store `data/dev/market.duckdb` after the 2026-12-25 backfill (`alphaprint engine market status`
prints the full, current version).

**Prices** (equity series, NSE; every session from 2020-01-01 to 2026-12-24, weekend special
sessions included, no gaps; delivery missing only where NSE prints `-`):

| Year | Sessions | Rows | Symbols | ISINs | Rows with delivery |
|---|---|---|---|---|---|
| 2020 | 252 | 445,491 | 2,031 | 2,024 | 393,556 |
| 2021 | 248 | 463,557 | 2,196 | 2,216 | 404,165 |
| 2022 | 248 | 504,751 | 2,325 | 2,342 | 460,157 |
| 2023 | 246 | 544,039 | 2,603 | 2,589 | 484,216 |
| 2024 | 248 | 623,582 | 2,915 | 2,954 | 543,709 |
| 2025 | 249 | 701,431 | 3,267 | 3,272 | 637,962 |
| 2026 | 243 | 784,492 | 3,818 | 3,820 | 730,349 |

Indices: `NIFTY 50`, `NIFTY 500`, `NIFTY MIDCAP 150`, `NIFTY SMLCAP 250`, 1,734 bars each,
2020-01-01 to 2026-12-24. Securities: 4,667 ISINs (3,254 listed today, 1,413 recovered from
prices, 991 with `delisted_on`); symbol_history 5,355 rows. Market cap: monthly from Feb 2024
(93,768 rows).

**Corporate actions** (distinct symbol / ex-date / type; 11,885 rows incl. older-ISIN copies):

| Year | Split | Bonus | Rights | Dividend | Buyback | Other |
|---|---|---|---|---|---|---|
| 2020 | 12 | 31 | 20 | 1,050 | 28 | 11 |
| 2021 | 30 | 54 | 26 | 1,256 | 26 | 3 |
| 2022 | 54 | 76 | 22 | 1,384 | 31 | 14 |
| 2023 | 55 | 55 | 39 | 1,515 | 31 | 15 |
| 2024 | 68 | 80 | 63 | 1,590 | 39 | 14 |
| 2025 | 58 | 71 | 62 | 1,706 | 14 | 19 |
| 2026 | 46 | 52 | 52 | 1,939 | 40 | 12 |

Check against prices: of 681 splits/bonuses with bars on both sides of the ex-date, the
ex-date close / previous close is within 15% of `adj_factor` for 630 and within 25% for 680
(the rest are real price moves, e.g. DVL +40%). Adjusted series are continuous across ISIN
changes (EICHERMOT 1:10 Aug 2020, DIXON 1:5 Mar 2021, IRCTC 1:5 Oct 2021).

**Events**:

| Year | bulk_deal | block_deal | surveillance_change | ipo_anchor |
|---|---|---|---|---|
| 2020 | 6,992 | 184 | 6,516 | - |
| 2021 | 13,053 | 564 | 5,590 | - |
| 2022 | 12,290 | 2,783 | 3,978 | 42 |
| 2023 | 18,756 | 1,097 | 4,873 | 89 |
| 2024 | 26,685 | 1,556 | 8,307 | 205 |
| 2025 | 19,407 | 2,026 | 6,557 | 187 |
| 2026 | 30,145 | 1,920 | 7,160 | 176 |

Surveillance events by list: asm_st and asm_lt every year from 2020; esm from mid-2023 (first
ESM circular list); gsm 2020-2023 from circular stage moves (144-302 a year), 2024+ from
REG_IND (209-393 a year). 149 events carry `source_switch`. Surveillance PIT is observed
(Last-Modified) for REG_IND-era events, estimated for circular-era ones.

**IPOs** (2022-2026: 976 issues, 699 with an anchor book):

| Year | Mainboard issues / anchor books / parsed | SME issues / anchor books / parsed |
|---|---|---|
| 2022 | 41 / 36 / 30 | 56 / 6 / 4 |
| 2023 | 57 / 51 / 41 | 120 / 38 / 28 |
| 2024 | 88 / 81 / 73 | 177 / 124 / 94 |
| 2025 | 99 / 96 / 85 | 117 / 91 / 74 |
| 2026 | 139 / 129 / 123 | 81 / 47 / 38 |

Anchor parse quality (parsed shares vs the anchor portion stated on the IPO page): `table`
182 issues, 100% within 10%; `text` 21, 100%; `text_loose` 75, 83%; `ocr` 312, 68%; `none`
94 (nothing parsed); `missing` 15 (document gone, early 2022).

## Known gaps

- **GSM before 2024 is reconstructed from changes, not lists.** NSE published no daily GSM
  list before REG_IND, only "moving to Stage N" PDFs and periodic "relaxation" zips. Those are
  stored in `mkt_surveillance_changes` and become gsm events (`payload.from_circular = true`)
  dated before the first REG_IND snapshot: a move to Stage I is an `entry`, to a higher stage
  a `stage_change` (direction up, previous stage unknown); a relaxation from Stage I is an
  `exit`, from a higher stage a `stage_change` one stage down. Stage-0 shortlisting (from 2023)
  was never announced by circular, so it is missing before 2024.
- **Surveillance before 2020** is not collected (circulars exist back to 2018).
- **Live surveillance API** returns only today's lists; it is snapshotted daily (`source =
  'api'`) for cross-checks, not used for events.
- **Anchor PDFs that are scans** need tesseract (`ipo-ocr`); OCR names are approximate and
  only 68% of OCR parses land within 10% of the stated anchor book (shares from shaded rows
  are often lost). 94 anchor documents parse to nothing (`none`) and 15 are gone (`missing`);
  those events carry the anchor size and lock-in dates but no investor list. Use
  `parse_coverage` before trusting `fpi_share`.
- **ESM history starts mid-2023** (the first ESM circular list); the first snapshot of each
  list is a baseline, so names already listed on 2 Jan 2020 (ASM) have no entry event.
- **Surveillance snapshots from circulars are estimated in time** (zip file times + 30 min);
  REG_IND-era ones use the server's Last-Modified.
- **Investor categories** are heuristics on names; FPIs with Indian-looking names and Indian
  AIFs without an "AIF/Category" marker can be misfiled.
- **Allotment date** is estimated from listing dates, not read from the basis-of-allotment
  notice.
- **Corporate actions**: mainboard announcement times are unknown (only ex-dates). Rights
  factors need the cum-rights close in `prices_daily`. Demerger ratios are not parsed (no
  factor).
- **Holidays** come from the current-year list only; next-year holidays are unknown until NSE
  publishes them.
- **Market cap before February 2024**: the press zip carries `MCAP{date}.csv` only from
  1 Feb 2024. Before that, `mkt_market_cap` is built from NSE's market-cap ranking lists
  (31 Dec / 31 Mar each year, Dec 2019 to Mar 2024): shares = list market cap / close on the
  list's session (`source = 'nse_mcap_list'`), then carried to each monthly sample with NSE
  symbol changes and split/bonus factors from `corporate_actions`
  (`source = 'nse_mcap_list_carried'`). Not covered: SME stocks (the lists are mainboard only),
  stocks listed after a list until the next one (up to 9 months, Apr to Dec), and share
  changes from rights, QIPs, preferential issues or ESOPs between lists. Press-zip rows are
  `source = 'nse_pr_zip'`.
- **BSE** prices and deals are not collected.

## Requests to coordinator

1. **Cross-process pacing in `alphaprint.core.http.Fetcher`.** Pacing is per process; several
   workstreams hitting NSE at once exceed 1 request / 3 s in total. This workstream uses
   `alphaprint.engine.market.common.shared_pace` (a file lock per host) and could donate it to core.
2. **`Fetcher._warm_nse` is outside the retry loop.** A connection timeout on the NSE home
   page raises a raw curl `Timeout`/`CurlError` (not `FetchError`) and killed a backfill here.
   `market.common._get_with_network_retry` works around it (one retry after 30 s, then a
   `FetchError`); a try/except in `_warm_nse` would fix it for every workstream.
3. **Declare `pypdfium2`** (already installed via pdfplumber) as a direct dependency; `ipo.py`
   uses it to render scanned PDFs for OCR. tesseract is an optional system binary.
4. **A stable security id** across ISIN changes would let `Store.prices(adjusted=True)` drop
   the duplicated corporate-action rows (`link_isins`).
5. **openpyxl** is not needed (a minimal xlsx reader lives in `market/xlsx.py`), but would be
   welcome if other workstreams read Excel.
6. `fetch_log` has no place for HTTP headers; Last-Modified is kept as a raw
   `<key>.headers.json` next to the file.
