# Workstream status: crypto

Owner: the crypto workstream. Contracts: docs/ARCHITECTURE.md.

## What works

All in `src/alphaprint/crypto/`. Tests: `uv run pytest tests/crypto` (53 tests on recorded samples in
`tests/fixtures/crypto/` and synthetic data; no network). Lint:
`uv run ruff check src/alphaprint/crypto tests/crypto`.

| Module | What it does |
|---|---|
| `universe.py` | BTC/ETH core + 35 altcoins (Binance USDT pairs), incl. dead/migrated LUNA, FTT, MATIC. |
| `binance.py` | Spot daily klines (keyless JSON API) and the futures bulk archive: funding, premium index, quarterly contracts (USD-M and COIN-M), daily open-interest metrics. Pure parsers + collector. |
| `deribit.py` | DVOL, perpetual funding, a 30-day 25-delta risk reversal from the live chain (`book_mark`) and a proxy from archived trades (`trades_1h`, widened to `trades_4h` on thin days). Black-76 delta. |
| `rawio.py` | Fetch-or-reuse: every download kept with `save_raw`, every network fetch logged with `Store.log_fetch`; finished archive files re-read from disk; `--offline` re-parses raw only. |
| `tables.py` | The `cx_` tables and upserts. |
| `pipeline.py` | `backfill` (2020+) and daily `collect`; coverage report. |
| `unlocks.py`, `data/unlocks.csv`, `data/seed_unlocks.py` | Token-unlock calendar, loader/validation, and the documented seed generator. |
| `features.py` | Daily market features for S8 (annualised basis and funding, premium, RR25, DVOL, OI), point-in-time stamped. |
| `signals.py` | S7 unlock veto and S8 crash-risk throttle, as `SignalOutput`s. |
| `backtest.py` | Daily core + sleeve backtest with S7/S8, fees, slippage and Indian crypto tax (FIFO lots, 30% per profitable sell, no set-off, 1% TDS credited at FY end). |
| `report.py` | Markdown report + PNGs + CSVs in `data/reports/crypto/`. |
| `cli.py` | `uv run alphaprint crypto backfill / collect / status / signals / backtest`. |

## How to run

```bash
export ALPHAPRINT_STORE=data/dev/crypto.duckdb
uv run alphaprint crypto backfill                    # full 2020+ history; re-runnable (~1 h first time)
uv run alphaprint crypto backfill --offline          # rebuild cx_ tables from data/raw only, no network
uv run alphaprint crypto collect                     # daily: last weeks of every source + live skew
uv run alphaprint crypto status                      # coverage per series
uv run alphaprint crypto signals [--min-pct 1.0]     # S7 + S8 -> signals table (run_id crypto-...)
uv run alphaprint crypto backtest [--fee 0.001] [--slippage 0.0005] [--min-pct 1.0]
uv run python -m alphaprint.crypto.data.seed_unlocks > src/alphaprint/crypto/data/unlocks.csv  # regenerate seed
```

`collect` should run once a day after 00:30 UTC (06:00 IST), when the previous daily candle has
closed and the archive has published the previous day's files.

## Sources and rate limits (all free and keyless)

| Source | Host | What | Our pacing | Published limit |
|---|---|---|---|---|
| Binance spot klines | `data-api.binance.vision/api/v3/klines` | daily OHLCV, 1,000 per call | 0.25 s | 6,000 weight/min per IP; klines cost 2 |
| Binance bulk archive | `data.binance.vision/data/...` | futures `fundingRate` (monthly files), `premiumIndexKlines` 1d, quarterly `klines` 1d, `metrics` (daily files, 5-min OI) | 0.1 s | none published (S3/CloudFront) |
| Archive listing | `s3-ap-northeast-1.amazonaws.com/data.binance.vision` | which files exist | 0.2 s | S3 |
| Deribit public API | `www.deribit.com/api/v2/public` | DVOL, perp funding, live option chain | 0.25 s | credit-based; public calls ~20/s sustained |
| Deribit history | `history.deribit.com/api/v2/public` | archived option trades | 0.25 s | as above |

Not used, and why: `fapi/api/dapi.binance.com` (Indian ISPs sinkhole `*.binance.com`; we do not
route around the block), CoinGlass, Glassnode, Dune, Arkham, DeFiLlama unlocks (paid or
restricted).

Volumes: the first full backfill made 8,430 requests (5,440 archive files, 4,150 of them daily OI
files; 2,755 Deribit calls, mostly archived option trades; 139 listings; 96 spot pages) in about
55 minutes plus 7 for the skew refresh, and saved about 325 MB of raw files (251 MB of it
Deribit trades). A daily `collect` is about 330 requests and takes about 2.5 minutes.
`backfill --offline` rebuilds the spot and futures tables from raw in under a minute.

## Point-in-time rules per source

The stamp is always when the value became knowable; nothing is used before it.

| Data | Stamp | Rule |
|---|---|---|
| Spot and futures daily candles | `close_time` (23:59:59.999 UTC) | Candles not closed at fetch time are dropped, never stored. |
| Binance funding | `funding_time` (settlement, 00/08/16 UTC) | Day d's annualised funding uses settlements stamped inside d. |
| Deribit funding | hourly `timestamp` | Fills days Binance has not archived yet (the current month), shifted by the median Binance-minus-Deribit gap over the last 180 overlapping days. |
| Open interest | last 5-minute snapshot of the UTC day | |
| DVOL | `open_time + 1 day` | Today's forming candle is dropped. |
| RR25 `book_mark` | snapshot time | Live chain, taken by `collect`. |
| RR25 `trades_1h` / `trades_4h` | end of the day's window (24:00 UTC) | Archived trades of 23:00-24:00, or 20:00-24:00 when the last hour has fewer than 5 trades on either 25-delta wing. |
| Unlock calendar | `known_since` (+1 day) | A veto never starts before the day after its schedule became public, and ends on `superseded_on` when a later announcement cancelled or moved the unlock (dYdX 2023, Starknet 2024, Ethena 2026, Jupiter 2026). |
| Features | `available_at` = next 00:00 UTC | Every input above is at or before it; a day still in progress is dropped. |
| Signals | S7 `as_of` = window start; S8 `as_of` = the feature row's `available_at` | |
| Backtest | decide at the close of day d, fill at the open of day d+1 | Not `Store.next_open`, which models NSE hours; crypto trades 24/7 on UTC daily candles. |

## Signals and thresholds

### S7, unlock veto

- Evidence: Keyrock, 16,000+ unlocks across 40 tokens: about 90% saw negative price pressure;
  team unlocks were worst (median about −25%), with declines starting 30+ days ahead and
  accelerating in the final week; prices stabilised about 14 days after; ecosystem unlocks were
  the only positive category. Vendor study, no significance tests.
- Rule: per token and date, sum team + investor rows public at the time. If the sum is at least
  **1.0% of total supply** (`--min-pct`), veto the token from **30 days before to 14 days after**
  the unlock. Overlapping windows of one token are merged into one `SignalOutput` (all event ids
  kept). Ecosystem and other categories never veto.
- Output: `SignalOutput(S7, veto, symbol=<token>, isin=None, expires_at=window end)`.

### S8, crash-risk throttle

- Evidence: BIS WP 1087 (crypto carry: average over 10% a year, up to 60%; high carry predicts
  crashes); decay since 2024 (carry Sharpe negative in 2025, arXiv 2510.14435; funding predicts
  only at ≤ 8 h; options skew weaker after the January 2024 ETFs, SMU 2026). So it is used only
  to scale exposure, never to enter.
- Inputs: carry = larger of BTC and ETH 7-day mean annualised quarterly basis (nearest contract
  with ≥ 30 days to expiry; USD-M, COIN-M before 2021); funding = larger of BTC and ETH 7-day mean
  annualised perpetual funding; skew = BTC 3-day mean 30-day 25-delta RR (ETH if BTC missing).
- Scores (set a priori from the sources, not fitted): carry 0 at **15%**, 1 at **40%**; funding 0
  at **20%**, 1 at **50%** (Binance's neutral funding is about 11% a year); skew 0 at **−5**, 1
  at **−15** vol points, weighted **2/3**.
- strength = 1 − **0.75** × max(scores), so 0.25 to 1. One output per day below 1, expiring 36 h
  after its `as_of`; `isin` and `symbol` None (market-wide).

## Results (see `data/reports/crypto/`)

Report: `data/reports/crypto/crypto_backtest_20261225.md` (+ `crypto_equity_*.png/csv`,
`crypto_s8_*.png`, `crypto_trades_*.csv`). 2020-01-01 to 2026-12-24, 1,000,000 USDT, fee 0.10% +
slippage 0.05% per side, India tax. After-tax value = everything sold on the last day, all tax
settled.

| Variant | After-tax CAGR | Max DD | Trades | CAGR with no tax |
|---|---|---|---|---|
| S7 + S8 (strategy) | +11.3% | −82% | 1,342 | +23.4% |
| S7 only | +26.6% | −82% | 512 | +36.4% |
| S8 only | +11.2% | −82% | 1,376 | +23.8% |
| Rules only (core 70% BTC/ETH 60/40 + 8-slot sleeve, no signals) | +27.0% | −82% | 525 | +36.6% |
| Buy & hold BTC | +26.2% | −77% | 1 | (+31.7%) |
| Buy & hold BTC/ETH 60/40 | +30.7% | −77% | 2 | (+36.7%) |

What it says:
- **S8 as specified fails on this sample, before and after tax.** It cut exposure on 743 days
  (2020: 156, 2021: 202, 2023: 13, 2024: 92, 2025: 61, 2026: 219; 280 of them on skew alone,
  which exists only from December 2024). In 2020-21 carry stayed high through rallies (Q1 2021
  averaged 0.32 exposure), and it did not soften the 2022 crash, which came with low carry. After tax it
  is worse: each cut sells gains at 30% and buys back higher. The crash-risk evidence is partly
  there (7-day basis of 25-40%: mean 30-day BTC return −8.4%, P(30-day drawdown worse than −20%)
  33% against 6-15% at lower carry; 2024-26 skew-driven throttle days: −2.2% against +3.4%), but
  the throttle gives up more upside than it saves. Thresholds were not re-tuned to the sample.
- **S7 barely moves the portfolio** (−0.4 pp) because the sleeve holds the 8 most liquid
  altcoins and the unlocking tokens are rarely among them. As an event study it agrees with
  Keyrock in direction: across 71 qualifying unlocks the token lagged BTC by a median 16.8% in
  the 30 days before (all 30-day windows of the same tokens: median −9.1%) and kept lagging over
  the 14 days after (mean −4.0%).
- **The tax wall dominates.** Buy-and-hold BTC/ETH beats every rule-based variant after tax;
  the rules-only book pays tax every year and cannot set off 6.8M USDT of losing sells.
- Next steps worth testing (not done): S7 as a filter on an unlock-heavy sleeve; S8 as a cap on
  new buys only (no forced sells); a calibration of `trades_1h` against `book_mark` once both
  exist for the same days.

## Decisions

- Futures history comes from the bulk archive, not the JSON API (blocked here and the
  architecture prefers bulk files).
- Quarterly basis uses USD-M contracts where they exist (from 2021) and COIN-M before that.
- Funding is collected for BTC and ETH only; S8 is market-wide. `--futures` takes more assets.
- The unlock CSV gained two point-in-time columns beyond the brief, `known_since` (required) and
  `superseded_on`, plus `note`.
- `pct_supply` is percent of total (max or genesis) supply, as vesting documents state it.
- Backtest accounting is in USDT. Taxable gain = proceeds − FIFO cost; fees are not deductible
  (s.115BBH allows only the cost of acquisition); each sell is taxed on its own.
- The S8 thresholds were not changed after seeing the results.
- Sleeve: top 8 altcoins by 30-day median quote volume, rebuilt weekly with hysteresis, so S7
  acts only when an unlocking token is liquid enough to be in the sleeve.

## Known gaps

- **Unlock calendar completeness.** Seeded: ARB, OP, APT, TIA, PYTH, ENA, STRK, DYDX, APE, JUP
  (team/investor schedules) and XRP's monthly escrow (category other): 723 rows. Not seeded:
  SUI (the Sui Foundation publishes only an aggregate circulating-supply chart and API, no
  per-category amounts; trackers disagree), SEI (conflicting public schedules), WLD (lock-up extended in 2024; daily
  linear), IMX, AXS, SAND, AVAX, UNI, NEAR, ICP, FIL, SOL (older or continuous vesting; no
  reliable public per-date amounts found). Large caps BNB, ADA, DOGE, DOT, LINK, LTC, TRX, ATOM,
  AAVE have no team/investor cliffs in 2020+. Category splits and monthly amounts marked
  "derived" in `note` are computed from allocations and vesting terms; some cadences
  (daily vs monthly streaming) are aggregated by month.
- **Skew history** starts 2024-12 (Deribit keeps archived trades about two years) and the
  `trades_1h` proxy is cruder than the live `book_mark` estimate; no overlap yet to calibrate one
  against the other. Before 2024-12, S8 runs on carry and funding only. DVOL starts 2021-03-24.
- **Funding for the current month** comes from Deribit with a fitted offset until Binance
  archives the month.
- **Open interest** starts 2020-09-01 for BTC and 2021-12-01 for ETH (the archive's coverage).
  It is stored but not used by S8.
- **Survivorship**: the universe was picked in late 2026. LUNA, FTT, MATIC are kept; LUNA's
  reused ticker is split at its gap (`LUNA#2`). MATIC→POL migration is treated as a sale.
- **INR**: gains are in USDT; real Indian tax is on INR values (rupee depreciation adds taxable
  gains). The USDT-INR premium is not modelled.
- **Live venue**: Binance is blocked by Indian ISPs; paper/live trading needs an FIU-registered
  venue (e.g. CoinDCX) and its own fee schedule.

## Requests to coordinator

1. Scope crypto signals away from equities. The backtest engine applies a throttle or veto with
   no isin to every holding, so S8 (market-wide, isin and symbol None per the contract) would cut
   Indian equity exposure if a crypto run were loaded. Options: an `asset_class` field on
   `SignalOutput`, or a `CRYPTO:` symbol convention. Until then, equity backtests must exclude
   run ids starting `crypto-` (or codes S7/S8).
2. Add `EventType.TOKEN_UNLOCK` (payload: token, category, amount, pct_supply, superseded_on) so
   the calendar can also live in `events` with `first_public_at = known_since`. S7 reads the CSV
   / `cx_unlocks` meanwhile, with the same point-in-time rule.
3. `Store.next_open` is NSE-specific; please note in ARCHITECTURE.md that crypto fills at the next
   UTC daily candle open.
4. `src/alphaprint/core/store.py`: `.fetchone()` leaves an open result on duckdb 2.0.1 (see the
   signals workstream's note); crypto code avoids it.
