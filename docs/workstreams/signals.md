# Workstream status: signals

Owner: the signals workstream. Contracts: docs/ARCHITECTURE.md.

## What works

The seven India Tier 1 signals are implemented, tested and registered:

| Code | Module | Emits | One line |
|---|---|---|---|
| S1 | `s1_insider.py` | `long_entry`, hold 40 | Promoter/director/KMP open-market buys after a fall, in smaller stocks, no new pledge, liquid |
| S2 | `s2_preferential.py` | `long_entry`, hold 15 | First notice of a preferential allotment to promoters, in a small, calm stock |
| S3 | `s3_surveillance.py` | `veto` (renewed); optional weak `long_entry` | ASM short-term, ASM long-term or GSM entry or stage change, until an exit is in effect or N sessions |
| S4 | `s4_anchor_unlock.py` | `veto` | IPO anchor 30-day unlock: from the session before `lockin_30_end` to 4 sessions after |
| S5 | `s5_ratings.py` | `veto` + `exit` | Rating default, issuer not cooperating, or a downgrade of 2+ notches |
| S6 | `s6_pledge_sebi.py` | `veto` | Promoter pledge creation or invocation (Reg 31 events or PIT pledge rows); SEBI order naming the stock |
| S9 | `s9_bulk_deals.py` | `veto` | Bulk-deal buy: no new entry on trading days +1 to +5 ("don't chase"), with a buyer-filter hook |

Supporting modules: `params.py` (every tunable number), `registry.py` (`REGISTRY`, `run_signals`,
`monthly_counts`), `base.py` (point-in-time event view, run context, calendar, dedupe, output
builder), `features.py` (returns, volatility, liquidity, market-cap estimate, pledge lookup),
`ratings.py` (CRISIL/ICRA/CARE/India Ratings/Brickwork/Acuite/Infomerics scales to notches),
`cli.py`.

Tests: `uv run pytest tests/signals` (136 tests, about 30 s) and
`uv run ruff check src/alphaprint/signals tests/signals` are green. Every rule has unit tests on
synthetic events and prices written through the public `Store` API, plus contract tests
(`tests/signals/test_contract.py`): every output's `as_of` is at or after the `first_public_at`
of each event it cites; events that become public after the run end change nothing; facts dated
inside the run but public later are used only once public; `Store.events` is never asked for
anything past the run end; runs are deterministic; splitting a run into halves gives the same
vetoes; the CLI writes, refuses a reused run id without `--replace`, and dry-runs.

## How to run

```bash
uv run alphaprint signals list                      # registered signals
uv run alphaprint signals params                    # effective parameters as JSON
ALPHAPRINT_STORE=data/dev/signals.duckdb uv run alphaprint signals run --start 2024-01-01 --end 2024-12-31 --run-id my-run
uv run alphaprint signals run --start 2024-01-01 --end 2024-12-31 --store <path> --run-id r1 \
    --codes S1,S3 --params overrides.json      # subset and parameter overrides
```

`run` writes to the `signals` table with `Store.write_signals` and prints a table of counts per
month (rows) and per `<code> <kind>` (columns). Options: `--replace` deletes earlier rows of the
same run id first; `--dry-run` computes and prints without writing (opens the store read-only).
The run covers outputs whose `as_of` lies in [start 00:00 IST, end 23:59:59 IST].

From Python: `alphaprint.signals.registry.run_signals(store, start_date, end_date, codes=None,
params=SignalParams.from_dict({...}))` returns sorted `SignalOutput`s.

Parameter overrides are JSON by section, for example
`{"s1": {"hold_days": 30}, "s3": {"max_days": {"asm_st": 10}}}`; unknown sections or keys raise.

## Point-in-time rules (how signals consume the store)

- Events are read only with `Store.events(as_of=run_end, types=..., since=...)` and then exposed
  through `PitEvents.visible(as_of=t)`, which drops anything with `first_public_at > t`. Every
  decision at time `t` uses only `visible(t)`.
- A daily bar counts as public from 18:00 IST on its trade date (`prices.bar_public_hour`):
  a disclosure at 11:00 sees only the previous session's bar. Prices are read with
  `Store.prices(..., adjusted=True)`; only ratios (returns, volatility) and traded value
  (close x volume, which adjustment leaves unchanged) are used, so the uniform rescaling by later
  splits leaks nothing. The one price-level filter (penny stocks) uses the unadjusted close.
- `as_of` of every output is at least the latest `first_public_at` of the events it cites;
  `make_output` raises `PitViolation` otherwise, and `run_signals` raises if an output falls
  outside the run. Calendar vetoes (S4, S3 renewals, S9 with `first_day > 1`) use 08:30 IST on
  the session they start, so `Store.next_open` maps them to that day's open.
- A veto cannot be shortened later without looking ahead. S3 therefore issues short slices: one at
  the announcement and a renewal every `refresh_days` sessions while no exit is public and in
  effect. The veto lapses within `refresh_days` of an exit.
- The same fact reported by NSE and BSE (or twice) is collapsed to its earliest copy (`dedupe`,
  keyed on the stock and the fields listed in each module); the kept row cites the ids of every
  copy that was public by then.
- Symbols are mapped to ISINs from the `securities` table and from events carrying both, so
  NSE (symbol-only) and BSE (ISIN) rows of one company share a key.
- The trading calendar is `Store.trading_days`, with holes of more than 5 missing weekdays filled
  with weekdays (a store backfilled in pieces should not make "5 sessions later" jump months;
  NSE never closes for a full week).

## Parameters and the evidence behind them

All live in `src/alphaprint/signals/params.py`. "Research" is `reports/India smart money leading
signals.md`; "engineering" marks choices the evidence does not pin down, to be re-estimated on
2020–2026 data by the backtest.

### Shared: prices and liquidity (`prices`, `liquidity`)

| Parameter | Default | Evidence / reason |
|---|---|---|
| `prices.bar_public_hour` | 18 | Bhavcopy is out by about 18:00 IST; earlier, only the prior session is known. Engineering. |
| `prices.nse_equity_series` | EQ, BE, BZ, SM, ST, SZ | Equity series; others (N*, GS, RR, IV, BL) are bonds, REIT units or block windows. BE kept because surveillance moves stocks there. |
| `prices.exchanges` | NSE, BSE | NSE first, BSE as fallback for BSE-only stocks with an ISIN. |
| `prices.history_cal_days` | 450 | Enough for a 250-session 52-week high and 63-session lookbacks. |
| `liquidity.adv_window` | 60 | About three months of sessions; matches the 3-month horizon of S1. Engineering. |
| `liquidity.min_adv_inr` | Rs25 lakh | Research asks for "a liquidity floor" without a number. Rs25 lakh median daily value keeps a Rs0.25–0.5 lakh position under 1–2% of a day's trade. Engineering. |
| `liquidity.min_traded_fraction` | 0.8 | Stocks that miss many sessions (suspension, trade-to-trade) cannot be entered or exited at the next open. Engineering. |
| `liquidity.min_price_inr` | Rs10 | Screens penny stocks, where SEBI's pump-and-dump orders concentrate. Engineering. |

### S1 insider-commitment composite (`s1`)

Evidence: five-day CAR only +0.59% for insider purchases (Brochet, Lee & Srinivasan); about 3% at
three months and 5.9% at six (Deuskar, Khatri & Sunder); buy-minus-sell 1.53% at three months and
8.22% at a year, with insiders buying after a 3.87% three-month slide (Krishnan & Rangan); 90-day
abnormal return 6.67% concentrated in smaller firms (DECISION 2026). Indian insiders are net
buyers and naive screens are public (Screener, Tickertape), so the edge is in conditioning.

| Parameter | Default | Evidence / reason |
|---|---|---|
| `categories` | promoter, promoter_group, director, kmp | The brief and research: promoters and insiders with control or information. Designated persons, relatives and employees excluded. |
| `min_value_inr` | Rs10 lakh | PIT Reg 7 disclosure threshold is Rs10 lakh a quarter; smaller trades are voluntary noise. Summed over qualifying buys in the stock on the disclosure day (after NSE/BSE dedupe). |
| `lookback_sessions` | 63 | "3-month return" in the brief; Krishnan & Rangan measure the pre-buy slide over three months. |
| `max_prior_return` | −5% | Insiders on average buy after a −3.87% slide; requiring at least −5% keeps the more contrarian half. Re-estimate. |
| `require_price_history` | true | Without 63 sessions of bars the drawdown condition cannot be checked. |
| `max_market_cap_cr` | Rs1,00,000 cr | Effects concentrate in smaller firms and are near zero in large caps (DECISION 2026; NSE-NYU for allotments). Applied only when a market cap is known or estimated. |
| `small_cap_max_cr` | Rs20,000 cr | Full size score at or below about the AMFI small-cap cutoff (rank > 250, roughly Rs20–33k cr in 2024–26). |
| `small_adv_inr` | Rs5 cr | Size proxy from median traded value when no market cap is available: full score at or below Rs5 crore a day. Engineering. |
| `first_buy_lookback_cal_days` | 365 | Research: "a first buy in years" is one of the conditioning variables; 12 months is the shortest reading. Bonus if no qualifying buy in the stock in the window. |
| `cluster_window_cal_days` | 30 | Several insiders buying within a month signals a shared view. Engineering. |
| `cluster_min_insiders` | 2 | Cluster bonus from two distinct insiders (by name). |
| `pledge_lookback_cal_days` | 90 | "No concurrent pledge creation" (research); pledging predicts crash risk (Kalia 2024; Chauhan, Mishra & Spahr 2021). A Reg 31 creation/invocation or a PIT pledge row in 90 days blocks. |
| `hold_days` | 40 | Research: hold about 20–60 trading days (one to three months); 40 is the middle. Validated to 20–60. |
| `rearm_cal_days` | 30 | One S1 entry per stock per 30 days, so a creeping acquisition filed daily is one trade, not twenty. |
| `warmup_cal_days` | 120 | Buys before the run start are scanned so the rearm rule sees entries made just before it. |
| Strength: `base_strength` 0.3; `w_drawdown` 0.15 (full at `full_drawdown` −30%); `w_value` 0.15 (log10(value / Rs10 lakh) / 2, so Rs10 crore is full); `w_first_buy` 0.10; `w_cluster` 0.10 (half for 2 insiders, full for 3+); `w_size` 0.10; `w_value_tilt` 0.10 (distance below the 52-week high, full at `value_tilt_full` 50%) | sums to 1.0 | Each weight is one of the conditioning variables the research names: drawdown, size of the commitment, first buy, clusters, smaller size, value tilt. Equal-ish weights until the backtest estimates them. |

Market cap: an explicit `market_cap_cr` or `shares_outstanding` in a payload wins; otherwise
shares outstanding are inferred from insider trades as `quantity / (post_pct − pre_pct)` when the
holding moved at least 0.05 points (rounding error under about 10%), median of the last ten.
The value tilt is a proxy (distance below the 52-week high) because the store has no book value.

### S2 promoter preferential allotment (`s2`)

Evidence (NSE-NYU white paper 2017–18): CAR −5 to +5 days 1.16% overall (t = 2.16), 2.23% for
below-median market caps, 2.11% for allotments to owner-managers, 3.21% over −21 to +21 for
low-volatility stocks, roughly zero for large caps. The window opens before the announcement, so
a follower captures only part.

| Parameter | Default | Evidence / reason |
|---|---|---|
| `stages` | board_approval, egm_notice | The first public notice; later stages of the same allotment do not re-fire. |
| `max_market_cap_cr` | Rs5,000 cr | "Below-median market cap" of preferential issuers, which skew small. Re-estimate from the 2020–26 cross-section. |
| `max_adv_inr` | Rs5 cr | Size proxy when market cap is unknown. Engineering. |
| `vol_window` | 60 | Sessions for daily-return volatility. |
| `max_daily_vol` | 3% | Stands in for "below-median volatility": Indian small caps run about 2.5–3.5% a day. An absolute cap, not a cross-sectional median, until the backtest can compute the median per date. |
| `require_price_history` | true | Volatility needs 60 sessions. |
| `dedupe_cal_days` | 120 | Board approval to EGM notice to approval spans weeks; an earlier promoter allotment notice in the stock within 120 days suppresses a re-fire. |
| `apply_pledge_guard`, `pledge_lookback_cal_days` | true, 90 | Same "no concurrent pledge" condition as S1 (one long engine). |
| `hold_days` | 15 | Brief: about 10–20 days; the effect is a days −5 to +5 (up to ±21) window. Validated to 10–20. |
| Strength: `base_strength` 0.5; `w_owner_manager` 0.2 (promoters take ≥ 50% of the issue); `w_low_vol` 0.15 and `w_small` 0.15 (each scaled 0.5–1 by how far under the cap); `warrant_penalty` 0.1 | | Owner-manager allotments earn 2.11%; low-vol and small are the strongest splits. Warrants need only 25% paid up front, a weaker commitment. |

### S3 surveillance entries (`s3`)

Evidence: of 218 short-term ASM entries (Nov 2018–Feb 2019), 69% followed a five-day run-up
averaging +22.96%; 92 of 151 run-up stocks reversed −9.21% within five days (Chari & Inamdar).
GSM entries are announced about 10 days before they take effect, the gap against matched stocks
keeps widening after Stage I, and exits lift prices and liquidity (Aggarwal, Bhatia & Zaveri).

| Parameter | Default | Evidence / reason |
|---|---|---|
| `lists` | asm_st, asm_lt, gsm | The brief. `esm` (SME) can be added. |
| `max_days` | asm_st 20, asm_lt 60, gsm 120, esm 60 sessions | ASM-ST is reviewed weekly and the reversal is within 5 days, so 20 sessions is generous; LT-ASM and GSM persist for months and GSM underperformance keeps widening. Counted from the later of announcement and effective date. |
| `refresh_days` | 5 | Renewal interval: the veto lapses within a week of an exit in effect. |
| `runup_sessions`, `strong_runup` | 5, +15% | Reversal evidence is for entries after a five-day run-up (+22.96% average); a run-up of 15%+ gets full strength. |
| `base_strength` | 0.7 | Entries without a run-up still lose liquidity (trade-to-trade, margins). |
| `gsm_exit_long` | false | Research: GSM exits lift prices and liquidity; a "mild long". Off by default as requested; when on, emits `long_entry` at the exit if the stock is on no other list and passes the liquidity floor. |
| `gsm_exit_strength`, `gsm_exit_hold_days` | 0.2, 20 | Weak and short until tested. |

The veto starts at the announcement (for GSM, about 10 days before it takes effect).

### S4 anchor unlock (`s4`)

Evidence: SEBI staff study, 242 mainboard IPOs (Apr 2022–Oct 2025): when over 10% of the anchor
book exits at the 30-day lock-in expiry, the stock falls 3.5% on average, about 6% at the median,
over T+29 to T+33; the 90-day unlock shows a near-zero effect; in issues under Rs250 crore 9.1% of
anchors exit at T+30; FPIs exit far faster than mutual funds.

| Parameter | Default | Evidence / reason |
|---|---|---|
| `days_before`, `days_after` | 1, 4 | Brief: from the trading day before `lockin_30_end` through 4 trading days after. Covers T+29 to T+33 whether `lockin_30_end` is day 30 or the last locked day (then T+34, a conservative extra day). |
| `include_90` | false | 90-day unlock effect near zero. |
| `small_issue_cr` | Rs250 cr | The study's smallest-issue bucket, where exits are largest. |
| `fpi_share_full` | 50% | FPI share of anchors (by shares, else by count) at or above this earns the full FPI bonus. Engineering. |
| Strength: `base_strength` 0.5, `w_small_issue` 0.25, `w_fpi` 0.25 | | How many anchors exit is unknown in advance; issue size and FPI share are the proxies the research names. Every IPO with an anchor book is vetoed; strength grades it. |
| `warmup_cal_days` | 150 | Anchor books are public at listing, 30+ days before the window. |

### S5 ratings (`s5`)

Evidence: negative abnormal returns before downgrades in India (Sehgal & Mathur; 2010–2021
study), leading the price in small and mid caps and lagging it in large ones; Gensol cut to D by
CARE six weeks before SEBI's interim order, on the way to an ~89% fall. Research: monitor D,
Issuer Not Cooperating, multi-notch cuts, and the delay before other agencies follow.

| Parameter | Default | Evidence / reason |
|---|---|---|
| `actions` | default, issuer_not_cooperating | The brief and research. Detected by `action`, or by a new rating of D, or "NOT COOPERATING" in the rating text. |
| `min_downgrade_notches` | 2 | "Multi-notch". Notches from the payload's `notches`, else from `old_rating`/`new_rating` on the same scale (long or short). |
| `veto_below_investment_grade` | false | A one-notch cut into BB+ or lower; plausible (covenants, lender behaviour) but not in the evidence, so off. |
| `veto_days` | 60 | Gensol: six weeks from the D rating to the SEBI order; drift runs days to weeks. 60 sessions is about three months. A second agency following later issues a fresh veto. |
| `emit_exit` | true | The doc's role is "veto and exit"; the explicit `exit` duplicates the veto's implied exit for consumers that act on `exit` only. |
| Strengths: `default_strength` 1.0, `not_cooperating_strength` 0.8, notch cuts `min(1, 0.6 + 0.1 n)`, `junk_strength` 0.6 | | Severity order. Engineering. |

Several actions on one stock on one IST day make one veto at the earliest.

### S6 pledges and SEBI orders (`s6`)

Evidence: heavy promoter pledging predicts crash risk and lower firm value (Kalia 2024; Chauhan,
Mishra & Spahr 2021); creation draws a negative reaction only in univariate tests, and release is
not a buy signal (ISB). SEBI pump-and-dump orders arrive 7–10 months after the activity, so they
make a blacklist, not a timing signal.

| Parameter | Default | Evidence / reason |
|---|---|---|
| `pledge_actions` | creation, invocation | Release excluded (no support for "buy on release"). |
| `insider_pledge_txns` | pledge, pledge_invoke | PIT rows with these `txn_type`s count as creation and invocation. |
| `min_pct_of_capital` | 0 | Optional floor on `pct_of_capital` for creations. Engineering. |
| `pledge_veto_days` | 60 | About 90 calendar days, the same window S1 uses for "no recent pledge". |
| `creation_strength`, `invocation_strength` | 0.6, 1.0 | Invocation is a forced sale; creation a risk flag. |
| `sebi_order_veto_days` | 120 | About six months: orders mark scrips to avoid for a long time. Engineering. |
| `sebi_order_types` | all | Optional allow-list of `order_type`s. |
| `sebi_order_strength` | 1.0 | |

SEBI orders without an ISIN or symbol are ignored (signals key to a security, never a person).

### S9 bulk deals (`s9`)

Evidence: Rajvanshi, 81,506 NSE bulk deals 2010–19 (IIM Calcutta WP 863): buy-only deals by
single individuals earn +2.84% over days −7 to −1 and +6.30% including the deal day, +0.71% on
day +1, then negative on each of days +2 to +5 (about −0.84%). NSE publishes by 21:00.

| Parameter | Default | Evidence / reason |
|---|---|---|
| `first_day`, `last_day` | 1, 5 | The brief: veto days +1 to +5. `first_day = 2` would allow the day +1 continuation; the veto then starts at 08:30 on day +2. |
| `require_buy_only` | true | The evidence is for buy-only deals: a client who also sold the stock that day is churning, not accumulating. |
| `include_block_deals` | false | Block deals behave differently (no average effect; promoter and institutional blocks positive). |
| `buyer_include_patterns`, `buyer_exclude_patterns` | none | Hook for the Phase 2 buyer-identity filter (long-only FPIs vs entities in SEBI orders). A custom callable can also be passed: `S9BulkDeals(buyer_filter=...)`. |

Several buy-side deals in one stock on one day make one veto.

## Data each signal reads (for the collectors)

| Signal | Event types and payload keys used | Optional keys that improve it |
|---|---|---|
| S1 | `insider_trade`: `person_category`, `txn_type`, `mode`, `value_inr`, `person_name`, `quantity`; `pledge`: `action` | `pre_pct`, `post_pct` (market cap), `market_cap_cr`, `shares_outstanding`, `txn_from`, `txn_to` (dedupe) |
| S2 | `preferential_allotment`: `stage`, `allottees[].category`, `shares`, `price` | `allottees[].shares`, `instrument`, `market_cap_cr` |
| S3 | `surveillance_change`: `list_name`, `action`, `effective_date` | `stage` |
| S4 | `ipo_anchor`: `lockin_30_end`, `issue_size_cr`, `anchor_investors[].category` | `anchor_investors[].shares`, `lockin_90_end` |
| S5 | `rating_action`: `action`, `new_rating`, `agency` | `old_rating`, `notches`, `instrument` |
| S6 | `pledge`: `action`; `insider_trade`: `txn_type`; `sebi_order`: `title`, `order_type` + isin/symbol | `pct_of_capital` |
| S9 | `bulk_deal`: `side`, `client_name`, `quantity`, `price`; `event_date` = trade date | |

All signals also read `prices_daily` (close, volume) through `Store.prices`.

## Runs on the dev stores

- 2026-12-25: `data/dev/market.duckdb` was idle, so it was copied read-only
  (`Store(path, read_only=True).snapshot(...)`) to my dev store `data/dev/signals.duckdb`:
  244k NSE bars on 138 sessions (Jan–Apr 2020 and Jul 2024), no events yet. `alphaprint signals run
  --start 2020-01-01 --end 2024-07-31` runs cleanly and emits 0 signals (no events).
  `data/dev/filings.duckdb` was being written by a running backfill, so it was not opened.
- Smoke test on a throwaway copy of those real prices with injected events (2020 crash): 5 of 6
  promoter buys fired (the sixth was correctly blocked by a pledge invocation), the three
  preferential allotments were filtered by the 3% volatility cap, S3 renewals stepped over the
  10 and 14 April 2020 holidays, and S4/S9 windows landed on the right sessions.
- Speed: S9 over 150,000 synthetic bulk deals runs in about 6 s.

## Known gaps

- No real events yet in the market or filings dev stores, so there are no real signal counts.
  Re-run with `run` once either store has events; take the snapshot when its collector is idle.
- Board independence (a conditioning variable in the research) is not available in the store.
- Value tilt is a proxy (distance below the 52-week high); market cap is estimated from insider
  holding changes unless a collector supplies `market_cap_cr` or `shares_outstanding`.
- S2's "low volatility" and "small" are absolute caps, not per-date cross-sectional medians.
- S1 loads each stock's price history with one query; a run over thousands of stocks will spend
  most of its time there (batching is a later optimisation).
- Auditor resignations appear in the requirements doc's veto layer but are not one of S1–S9;
  not built.
- BSE-only stocks need an ISIN on their events and BSE bars in `prices_daily` to pass the
  liquidity floor.

## Requests to coordinator

1. **duckdb 2.0.1: writes fail after `Store.trading_days()`/`next_open()`.** `trading_days` ends
   with `.fetchone()`, which leaves a pending result; the next `upsert_*`/`write_signals`
   (`con.register`) raises `ResourceInUseException`. Signals drains it with
   `con.execute("SELECT 1").fetchall()`. Fix in `store.py`: use `.fetchall()` in
   `trading_days`, `counts` and `last_fetch`. The backtest will hit this too. (Also noted in the
   shared notes folder.)
2. **`alphaprint snapshot` opens the source store read-write**, which runs `init_schema` (writes
   `meta`) and `CHECKPOINT` on another workstream's file and fails while its collector runs.
   Suggest `Store(store, read_only=True)` in the `snapshot` command.
3. **`Store.trading_days` inside the loaded range returns only dates with bars**, so a store
   backfilled in pieces has month-long holes. Signals fills holes of more than 5 weekdays; a
   holiday calendar (or the same fill) in core would help every workstream.
4. **Size data:** a `Store.securities()` accessor and shares outstanding (or market cap) per
   security, from the market-data workstream, would replace the market-cap estimate.
