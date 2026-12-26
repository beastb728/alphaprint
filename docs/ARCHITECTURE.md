# Alphaprint: architecture and workstream contracts

Alphaprint is a trading algorithm for Indian cash equities and crypto, built on public
smart-money footprints. The research behind it is `reports/India smart money leading signals.md`.

Phase 1 goal: an event store with point-in-time data, the Tier 1 signals (S1–S9), and a backtest
and paper ledger that test them on 2020–2026 data after Indian costs and tax.

## Layout and ownership

Five workstreams build in parallel, each in its own folders. **Edit only the folders you own.**

| Workstream | Owns (code) | Owns (tests) | Status file |
|---|---|---|---|
| Coordinator | `src/alphaprint/core/`, `src/alphaprint/cli.py`, `src/alphaprint/engine/cli.py`, `tests/conftest.py`, `tests/core/`, `pyproject.toml`, `uv.lock`, `docs/ARCHITECTURE.md` | `tests/core/` | — |
| Market data | `src/alphaprint/engine/market/` | `tests/engine/market/`, `tests/fixtures/engine/market/` | `docs/workstreams/market-data.md` |
| Filings | `src/alphaprint/engine/filings/` | `tests/engine/filings/`, `tests/fixtures/engine/filings/` | `docs/workstreams/filings.md` |
| Signals | `src/alphaprint/signals/` | `tests/signals/`, `tests/fixtures/signals/` | `docs/workstreams/signals.md` |
| Backtest | `src/alphaprint/backtest/` | `tests/backtest/`, `tests/fixtures/backtest/` | `docs/workstreams/backtest.md` |
| Crypto | `src/alphaprint/crypto/` | `tests/crypto/`, `tests/fixtures/crypto/` | `docs/workstreams/crypto.md` |

Rules for every workstream:

- Never edit another workstream's folders, `src/alphaprint/core/`, `tests/conftest.py`, `pyproject.toml`
  or `uv.lock`. If you need a contract change or a new dependency, write it under "Requests to
  coordinator" in your status file and work around it until it lands.
- No git commands that change state (no init, commit, branch, stash). The project is not under
  version control yet.
- Each workstream exposes its commands as a Typer `app` in its own `cli.py`
  (`src/alphaprint/<ws>/cli.py`, or `src/alphaprint/engine/<market|filings>/cli.py`). They are mounted
  automatically: `uv run alphaprint signals ...`, `uv run alphaprint engine market ...`.
- Keep your status file current: what works, how to run it, decisions, known gaps, requests.

## Tooling

- Python 3.12 via uv. Run everything with `uv run` (`uv run pytest tests/signals`,
  `uv run alphaprint ...`). Lint with `uv run ruff check src/alphaprint/<yours> tests/<yours>`.
- Available libraries: duckdb, pandas, pyarrow, numpy, scipy, matplotlib, curl_cffi, typer,
  python-dateutil, beautifulsoup4, lxml, pdfplumber, feedparser, tenacity, pytest, ruff.
- Unit tests never touch the network or the real store. Use the `store` fixture (fresh temp
  DuckDB) and small recorded samples under your `tests/fixtures/...` folder. Mark any live test
  `@pytest.mark.network`; those are skipped unless `ALPHAPRINT_NETWORK_TESTS=1`.

## The store (`alphaprint.core.store.Store`)

One DuckDB file. Tables: `securities`, `symbol_history`, `prices_daily` (unadjusted EOD bars with
delivery), `corporate_actions` (with `adj_factor`), `events`, `fetch_log`, `signals`, `meta`.

- **Locking.** DuckDB allows one writer process per file. During development each workstream uses
  its own store file: set `ALPHAPRINT_STORE=data/dev/<workstream>.duckdb` (e.g. `data/dev/market.duckdb`).
  `uv run alphaprint merge` combines them into `data/store.duckdb`: sources are opened
  read-only, each table comes from its owner's store (core tables from `market.duckdb`, `fil_`
  from `filings.duckdb`, ...), and a store a collector is writing is skipped and reported. Read another workstream's data from
  a copy (`uv run alphaprint snapshot data/dev/copy-of-market.duckdb --store data/dev/market.duckdb`,
  which opens the source read-only and never modifies it) or open it with
  `Store(path, read_only=True)`. DuckDB refuses both while the owner's collector is writing.
- **Schema upgrades.** `Store.init_schema` adds columns listed in `_MIGRATIONS`, so older dev
  stores upgrade in place when next opened read-write (schema version 2 added
  `signals.asset_class`).
- **duckdb 2.0.x.** Read single values with `fetchall()` (or `Store._scalar`), never
  `fetchone()`: a half-read result blocks the connection's next write.
- **Memory.** `Store` caps DuckDB at `ALPHAPRINT_DUCKDB_MEMORY` (default 2GB; DuckDB's own
  default is 80% of RAM, which starved a parallel backfill into being killed). Filters on lists
  use `col IN (SELECT unnest(?))`, which stays in the scan, not `list_contains`. Signals load
  events without the payload's bulky `raw` copy (`Store.events(drop_payload_keys=("raw",))`).
- **Trading calendar.** `Store.trading_days` returns dates with bars inside the loaded range.
  Where no bars exist (outside the range, or a backfill hole of more than 5 weekdays) weekdays
  stand in, minus NSE holidays from the market-data table `mkt_holidays` when it exists.
- **Extra tables.** Workstreams may create their own tables only with a prefix: backtest `bt_`,
  crypto `cx_`, signals `sig_`, market data `mkt_`, filings `fil_`. Create them from your own code.
- **Raw snapshots.** Every downloaded file is kept with `alphaprint.core.raw.save_raw(source, key, bytes,
  ext)` under `data/raw/<source>/YYYY/MM/DD/`, and each fetch is logged with `Store.log_fetch`.
  Parsers must be able to re-run from raw files without the network.

## Point-in-time rule (the most important contract)

Every `Event` carries `first_public_at`, the moment anyone could first have seen it.

1. Use the source's own dissemination timestamp when it gives one (BSE announcements carry IST
   times; NSE PIT filings carry a broadcast time).
2. Otherwise use the time we fetched it (`fetched_at`), for data collected live.
3. For backfilled history with no dissemination time, set a conservative estimate and
   `pit_estimated=True`. Document the rule per source in your status file. Examples:
   bulk/block deals: trade date 21:00 IST (NSE publishes by then); daily surveillance lists:
   effective date minus the notice days stated in the circular, else the evening before at 20:00.
4. Signals read events only through `Store.events(as_of=...)`. Backtests fill at
   `Store.next_open(first_public_at)`: before 09:15 on a trading day means that day's open,
   otherwise the next trading day's open. `next_open` is NSE-only: crypto fills at the open of
   the next UTC daily candle after `first_public_at`.

Timestamps are always timezone-aware (`alphaprint.core.timeutil.ist(...)`, `now_ist()`); naive
datetimes raise `NaiveDatetimeError`.

## Event payload vocabulary

`alphaprint.core.models.REQUIRED_PAYLOAD_KEYS` lists the minimum keys per `EventType`. Values below
are normalised to lowercase so signals can rely on them; keep the source's original fields too,
under `payload["raw"]`.

| Event type | Key | Allowed values |
|---|---|---|
| bulk_deal, block_deal | side | `buy`, `sell` |
| bulk_deal, block_deal | client_name | as published, stripped |
| insider_trade | person_category | `promoter`, `promoter_group`, `director`, `kmp`, `designated_person`, `immediate_relative`, `employee`, `other` |
| insider_trade | txn_type | `buy`, `sell`, `pledge`, `pledge_release`, `pledge_invoke`, `other` |
| insider_trade | mode | `market`, `off_market`, `preferential`, `esop`, `inter_se`, `gift`, `rights`, `bonus`, `conversion`, `other` |
| insider_trade | quantity, value_inr | numbers (shares, rupees) |
| insider_trade | optional | `pre_pct`, `post_pct`, `txn_from`, `txn_to` (ISO dates) |
| sast_disclosure | txn_type | `acquisition`, `disposal`, `other` |
| pledge | action | `creation`, `release`, `invocation` |
| pledge | optional | `pct_of_promoter_holding`, `pct_of_capital` |
| preferential_allotment | stage | `board_approval`, `egm_notice`, `shareholder_approval`, `in_principle`, `allotment` |
| preferential_allotment | allottees | list of `{name, category}` with category `promoter` or `non_promoter`; optional `instrument` (`equity`, `warrant`) |
| surveillance_change | list_name | `asm_st`, `asm_lt`, `gsm`, `esm` |
| surveillance_change | action | `entry`, `exit`, `stage_change`; optional `stage` |
| surveillance_change | effective_date | ISO date |
| rating_action | action | `upgrade`, `downgrade`, `default`, `issuer_not_cooperating`, `reaffirm`, `watch_negative`, `watch_positive`, `withdrawn`, `new` |
| rating_action | optional | `old_rating`, `notches`, `instrument`, `amount_cr` |
| ipo_anchor | anchor_investors | list of `{name, category, shares}` with category `fpi`, `mf`, `insurance`, `other` |
| ipo_anchor | dates | `listing_date`, `lockin_30_end`, `lockin_90_end` (ISO dates); `issue_size_cr` number |
| corporate_action | action_type | `split`, `bonus`, `dividend`, `rights`, `buyback`, `merger`, `other` |
| token_unlock | token, category | ticker as `symbol` too; category `team`, `investors`, `ecosystem`, `community`, `foundation`, `escrow`, `other` |
| token_unlock | amount, pct_supply | tokens unlocked; percent of circulating supply at the unlock |
| token_unlock | superseded_on | ISO date a later revision replaced this schedule entry, else null; `first_public_at` = when the entry became public (`known_since`) |

## Signal contract (`alphaprint.core.models.SignalOutput`)

Each signal emits `SignalOutput(signal_code, kind, as_of, reason, isin, symbol, strength,
hold_days, expires_at, event_ids, asset_class)` with `kind` one of `long_entry`, `exit`, `veto`,
`throttle`. `asset_class` is `in_equity` (default) or `crypto`; a veto or throttle with no
isin/symbol applies to every holding of its own asset class only. Equity backtests read
`Store.signals(asset_classes=["in_equity"])` (the backtest's `normalise_signals` filters by
default), so S8 never cuts stock exposure.

Off by default after the first tests (December 2026): S9, because bulk-deal buys drifted
*up* afterwards (+1.3% abnormal at 20 days), so the veto blocked good entries; and S8, which
cut the crypto after-tax CAGR from 30.7% to 11.2%. Both remain in the code: `signals run
--codes S9` and `crypto signals --s8` (and `BacktestConfig(use_s8=True)`) run them.
`as_of` is never earlier than the triggering event's `first_public_at`. Signals are deterministic
given the store and a date range, and record the event ids they used. Outputs are saved with
`Store.write_signals(outputs, run_id)`. The backtest consumes only `SignalOutput`s.

## Costs and tax (Indian equity delivery, late 2026, from the research)

STT 0.1% on buy and sell; NSE transaction charge 0.00307%; stamp duty 0.015% on buys; SEBI fee
₹10 per crore; GST 18% on brokerage plus exchange and SEBI charges; DP charge ₹15.34 per scrip
per sell day; brokerage ₹0 for delivery (Zerodha). Short-term gains 20%; long-term 12.5% above
₹1.25 lakh a year. Crypto: flat 30% on gains with no loss set-off, 1% TDS on sells. Treat these as
parameters, not constants.

## Legal and politeness rules for collectors

- Never bypass CAPTCHAs, logins or paywalls; skip sources that need them (GeM, trademark search,
  eCourts case status, NCLT case status).
- Use `alphaprint.core.http.Fetcher` (`get` and `post`). It paces requests per host (NSE 3 s, BSE,
  SEBI and CRISIL 2 s) across every collector process on the machine through lock files in
  `data/locks/` (`ALPHAPRINT_LOCK_DIR`), warms NSE sessions on both `nseindia.com` and `nseindia.in`,
  and turns network errors (warm-up included) into `FetchError` after its retries. Prefer
  archive and bulk files over JSON APIs. Download once, cache raw, re-parse from disk.
- NSE's terms of use ban automated collection: keep volumes low and never republish raw files.
- Key every signal to a company or security, never to a private person's movements.
