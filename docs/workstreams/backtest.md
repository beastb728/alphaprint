# Workstream status: backtest

Owner: the backtest workstream. Contracts: docs/ARCHITECTURE.md.

## What works

All in `src/alphaprint/backtest/`. Tests: `uv run pytest tests/backtest` (65 tests, synthetic prices and
signals built through the public `Store` API). Lint: `uv run ruff check src/alphaprint/backtest tests/backtest`.

| Module | What it does |
|---|---|
| `costs.py` | `IndianDeliveryCosts` (implements `CostModel`, every charge a parameter) and `LiquiditySlippage` (bucket by median daily traded value + square-root impact). |
| `tax.py` | `IndianEquityTax` (implements `TaxModel`): STCG/LTCG by financial year with set-off and 8-year loss carry-forward; rate schedule by transfer date. |
| `data.py` | `Calendar` (fill dates exactly as `Store.next_open`, checked against it in tests), `PricePanel` (unadjusted open/close, split/bonus share step, trailing median traded value, dividends), `normalise_signals`. |
| `engine.py` | `Simulator` / `run_backtest`: long-only cash account driven by `SignalOutput`s. |
| `metrics.py` | CAGR, volatility, Sharpe, max drawdown, turnover, cost and tax drag, hit rate, per-signal attribution, independent events, benchmark beta/alpha/IR, calendar-year returns. |
| `benchmark.py` | Equal-weight universe and a Nifty proxy from store prices. |
| `event_study.py` | Abnormal returns at +1/+5/+20/+60 trading days from the next open, date-clustered SEs. |
| `paper.py` | Paper ledger in `bt_paper_*` tables; idempotent `paper_step`. |
| `report.py` | Markdown report + PNG equity curve (strategy vs benchmarks, drawdown panel). |
| `cli.py` | `uv run alphaprint backtest run / event-study / paper-step / paper-show`. |

Scale check (synthetic, 500 stocks, 2020–2025, 3,000 entries + 200 vetoes): backtest 6 s,
benchmarks 1 s, event study of 3,000 events 6 s. Random signals give mean AR ≈ 0 at every horizon,
as they should with no look-ahead.

## How to run

Use your own store or a snapshot copy; `run` and `event-study` open it read-only.

```bash
# Backtest stored signals; writes data/reports/backtest_<run>_<start>_<end>.md and .png
uv run alphaprint backtest run --start 2020-01-01 --end 2026-11-30 --signals-run <run_id> \
    --store data/dev/copy-of-signals.duckdb [--codes S1,S2] [--capital 1000000] \
    [--max-positions 20] [--max-weight 0.10] [--adv-cap 0.02] [--hold-days 40] \
    [--no-liquidate] [--historical-tax] [--rf 0.065]

# Event study (how S1–S9 get re-tested on 2020–2026). Three event sources:
uv run alphaprint backtest event-study --signals-run <run_id> --codes S1 --kind long_entry --store ...
uv run alphaprint backtest event-study --event-type insider_trade --group-by person_category \
    --start 2020-01-01 --end 2026-11-30 --store ...
uv run alphaprint backtest event-study --csv events.csv --store ...      # columns isin|symbol, ts
#   [--horizons 1,5,20,60] [--benchmark ew|nifty] [--title ...] [--out-dir ...]

# Paper ledger (run each evening after EOD prices load). Needs a writable store.
ALPHAPRINT_STORE=data/dev/backtest.duckdb uv run alphaprint backtest paper-step --date 2026-12-24 \
    [--signals-run <id>] [--account default] [--force]
uv run alphaprint backtest paper-show --store data/dev/backtest.duckdb
```

From Python: `run_backtest(store, start, end, signals=[SignalOutput...] | run_id=...,
config=BacktestConfig(...))`, then `build_benchmarks`, `summarize`, `write_backtest_report`;
`event_study(store, events_df)`; `paper_step(store, day)`.

## Models and parameters

### Costs (`IndianDeliveryCosts`, defaults from ARCHITECTURE.md)

| Parameter | Default | Applies to |
|---|---|---|
| `stt_rate` | 0.1% | buy and sell value |
| `txn_charge_rate` | 0.00307% | both sides (NSE; BSE ≈ 0.00375%) |
| `stamp_duty_rate` | 0.015% | buys only |
| `sebi_fee_per_crore` | ₹10 | both sides |
| `gst_rate` | 18% | on brokerage + exchange charge + SEBI fee |
| `dp_charge_per_sell` | ₹15.34 (GST included) | once per scrip per sell day |
| `brokerage_rate`, `brokerage_flat`, `brokerage_cap` | 0, 0, none | per order |

Checks: ₹1 lakh round trip = ₹237.82 = **0.238%**; ₹10,000 = ₹37.59 = **0.376%** (before slippage).

### Slippage (`LiquiditySlippage`)

One-way bps = bucket(median daily traded value over the previous 60 bars, excluding the fill day)
+ `impact_bps` (100) × √(order value / median value). Buys fill above the open, sells below.

| Median daily value | ≥ ₹100 cr | ₹20–100 cr | ₹5–20 cr | ₹1–5 cr | ₹25 L–1 cr | < ₹25 L or unknown |
|---|---|---|---|---|---|---|
| bps | 5 | 10 | 20 | 40 | 75 | 150 |

Traded value is `turnover` when it is within 3x of close × volume (i.e. plainly in rupees),
otherwise close × volume.

### Tax (`IndianEquityTax`)

- Held > 12 months = long-term. STCG 20%; LTCG 12.5% above ₹1.25 lakh per financial year.
  **4% health and education cess on top** (`cess_rate=0.04`; set 0 for the bare rates). Surcharge
  and the basic exemption limit are ignored (assumes other income uses them).
- Gain = sale value − cost − transfer charges, **excluding STT** (not deductible, s.48). Each
  trade carries `taxable_gain` for this; `pnl` is the cash result.
- Set-off: current-year ST losses against ST gains, then LT gains (highest rate first); LT losses
  only against LT gains. Unused losses carry forward 8 years, oldest used first.
- Default applies today's rates to every year (what the strategy would pay going forward).
  `--historical-tax` / `regimes=HISTORICAL_REGIMES` uses 15% / 10% above ₹1 lakh for sales before
  23 July 2024 (exemption by the regime in force at the FY's end, so FY2024-25 gets ₹1.25 lakh).
- The engine pays each FY's tax from cash at the close of the FY's last trading day, and the
  final partial year at the end of a backtest.
- Dividends are credited on the ex-date net of `dividend_tax_rate` (31.2% = 30% slab + cess).

### Engine (`BacktestConfig` defaults)

| Parameter | Default | Meaning |
|---|---|---|
| `initial_capital` | ₹10,00,000 | starting cash |
| `max_positions` | 20 | equal-weight slots |
| `max_weight` | 10% | of equity per stock |
| `adv_cap` | 2% | order value ≤ 2% of trailing median daily traded value |
| `adv_window`, `adv_min_bars` | 60, 10 | median window; fewer bars → no entry |
| `default_hold_days` | 40 | trading days when a signal gives none |
| `default_veto_days` | 20 | trading days for a veto/throttle without `expires_at` |
| `min_trade_value` | ₹5,000 | smaller entries skipped |
| `throttle_tolerance` | 5% | trim only when gross > cap × 1.05 |
| `liquidate_at_end` | True | sell everything at the last close of a backtest |
| `suspicious_move` | 50% | flag a held stock's close-to-close move above this |

Daily order: corporate actions → sells at the open (hold expiry, exit signal, veto) → throttle
trim → buys at the open → mark at close → FY tax.

- **Fill timing**: every signal acts at `Store.next_open(as_of)`, at that day's unadjusted open
  ± slippage. Signals due before the backtest's first day are dropped (vetoes still apply).
- **Sizing**: slot = equity at the open × throttle / `max_positions`, capped by `max_weight` ×
  equity, `adv_cap` × median value, room under the throttle, and cash. Whole shares.
- **Ranking**: same-day entries by strength (desc), then as_of, code. No adding to a held stock
  (`already_held`), no entry on a day the stock has an exit signal or veto.
- **Exits**: after `hold_days` trading days (enter day t, exit at the open of t + hold_days), on
  an exit signal, or when a veto becomes active (forced exit at its next open).
- **Vetoes** block entries and force exits for `start ≤ day < end`, where end is the first open
  at or after `expires_at`. A veto or exit signal with no isin/symbol applies to every stock.
- **Throttles** (strength in [0,1]): market-wide (no isin) caps gross exposure and trims pro rata;
  stock-level scales that stock's slot. Several active → the smallest applies.
- **Splits/bonuses**: fills use unadjusted prices; on an ex-date the share count is divided by
  the `adj_factor` step (1:5 split → ×5, 1:1 bonus → ×2), cost basis unchanged. A held stock that
  moves > 50% overnight with no corporate action on file is flagged `suspicious_move`.
- **No price** (suspended/delisted): marked at its last close and flagged `stale_price`; an exit
  waits for the next bar (`exit_deferred_no_price`); at the end it is flagged `no_price_at_end`
  and liquidated at the last price (`end_of_test_stale`).

### Metrics

CAGR, volatility (√252), Sharpe (excess over rf = 6.5%), max drawdown with dates, Calmar,
one-way turnover per year (traded value / 2 / average equity), cost drag (CAGR with charges and
slippage added back minus pre-tax CAGR), tax drag (pre-tax minus after-tax CAGR), hit rate and
mean return of round trips (partial sells merged), per-signal attribution, and **independent
events** = min(distinct entry days, stock episodes), where overlapping trades in one stock count
once. Benchmarks: CAGR/vol/Sharpe/DD, strategy excess CAGR, beta, alpha, information ratio.

### Benchmarks

- Equal-weight universe: mean daily return of every EQ/BE security with a bar that day,
  split-adjusted via `corporate_actions.adj_factor`; delisted stocks count until their last bar;
  moves > 50% are dropped as probable data errors.
- Nifty proxy: a `NIFTY 50` series in `prices_daily` if present, else the top 50 by 60-day median
  traded value, re-ranked monthly, equal weight (liquidity stands in for market cap).

### Event study

Entry at the next open after the public time; exit at the open h trading days later (stale →
last close, flagged); AR = R − benchmark open-to-open return (market-adjusted). Mean AR with
CR1 standard errors clustered by entry date (`t_date`), also by entry month (`t_month`) and iid
(`t_iid`); hit rate; `mean_ar_net` deducts the ₹1 lakh round-trip charges plus 2× bucket
slippage. Events with no bar on the entry day are dropped with a reason. Output: markdown summary
+ per-event CSV in `data/reports/`.

### Paper ledger tables (`bt_` prefix)

`bt_paper_steps` (one row per account and step, with the saved engine state), `bt_paper_orders`
(orders and veto/throttle windows created from each step's signals), `bt_paper_fills`,
`bt_paper_positions` (snapshot per step), `bt_paper_cash` (cash and equity per processed trading
day), `bt_paper_flags` (data flags and skipped entries).

A step for date D reads signals public since the previous step up to the end of D (first step:
D itself plus vetoes/throttles from the 120 days before), processes every trading day after the
previous step up to D that has prices, and saves everything in one transaction. Orders due at an
open with no prices yet wait. Re-running a recorded step changes nothing; `--force` recomputes the
latest step (deterministic). Steps must go forward in date order.

## Decisions

- Health and education cess (4%) is included by default; STT is excluded from deductible costs.
- Today's tax rates are applied to all years by default; historical rates are an option.
- Tax is paid from the account at each FY end, so the equity curve is after tax.
- Open positions are sold at the final close (with costs) so the final equity is after exit costs.
- Unadjusted prices plus explicit share adjustment, so fills, integer shares and slippage use real
  prices.
- Event-study ARs use a market-adjusted model (no estimation window), robust for small caps
  with short histories.
- Duplicate signals across runs (same code, kind, security, as_of) are counted once.

## Point-in-time rules per source

The backtest reads no raw events except in `event-study --event-type`, which uses
`Store.events(...)` and `first_public_at`. Every fill is at `Store.next_open(public time)`. The
liquidity median for sizing and slippage uses only bars before the fill day. The Nifty proxy ranks
on trailing data shifted one day.

## Known gaps

- Not yet run on real data: no prices were loaded in the dev stores when this was written.
- Tax holding period for bonus shares uses the original purchase date (law: allotment date).
- Fractional shares can remain after bonus ratios like 2:3 (real accounts get cash in lieu).
- A delisted stock that never trades again holds its slot until the backtest ends.
- No calendar-time portfolio test in the event study yet (overlapping windows across dates are
  only handled by the month-clustered t-stat).
- The Nifty proxy is liquidity-ranked and equal-weighted, not free-float weighted.
- Crypto (30% flat tax, no set-off, 1% TDS) is not modelled here; the crypto workstream owns it.

## Requests to coordinator

- None blocking. Notes for other workstreams:
  - Market data: please keep `prices_daily.turnover` in rupees (not lakhs; the engine falls back
    to close × volume otherwise), fill `corporate_actions.adj_factor` for splits and bonuses,
    store cash dividends as `action_type='dividend'` with `amount` in rupees per share, and load
    the `NIFTY 50` index as a `prices_daily` row (symbol `NIFTY 50`, no isin) if you can.
  - Signals: give `hold_days` on long entries and `expires_at` on vetoes/throttles; `strength`
    ranks same-day entries; a veto or exit with no isin/symbol applies to every holding.
