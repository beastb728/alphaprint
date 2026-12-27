# Alphaprint

Alphaprint follows the footprints that big money leaves in public data and tests whether they
lead prices. It covers Indian cash equities (NSE/BSE) and crypto, with holding periods of days to
weeks.

Every input is a public, legally available record: insider and promoter trades, takeover and
pledge disclosures, preferential allotments, bulk and block deals, exchange surveillance lists,
IPO anchor lock-ins, rating actions, SEBI orders, crypto token unlocks and derivatives carry.
Each event is stamped with the moment it first became public, so backtests never peek ahead.

> **Not investment advice.** This is a research project. It gives no buy or sell calls, and
> past backtest results say nothing certain about future returns.

## Status

Phase 1 (data engine, Tier 1 signals, backtest and paper ledger) is built and tested.

| Part | What it does |
|---|---|
| `alphaprint engine market` | NSE prices with delivery data, corporate actions, bulk/block deals, surveillance lists, IPO anchors, indices, 2020 onward |
| `alphaprint engine filings` | NSE insider trades, SAST and pledges; BSE announcements with PDF parsing; CRISIL ratings; SEBI orders |
| `alphaprint signals` | S1 insider buying, S2 promoter preferential allotments, and vetoes S3–S6 (S9 bulk-deal veto off by default: bulk buys drifted up) |
| `alphaprint backtest` | Indian costs and tax, portfolio simulation, event studies, paper-trading ledger |
| `alphaprint crypto` | Binance and Deribit history, token-unlock calendar, S7 (S8 throttle off by default: it hurt after tax), taxed crypto backtest |


## Dashboard

```bash
uv run alphaprint dashboard run      # opens http://127.0.0.1:8501 (this computer only)
```

Or use **Alphaprint dashboard** in the app menu (`deploy/alphaprint-dashboard.desktop`, which runs `scripts/dashboard.sh`).

It's one dark web app, a small Starlette server plus a static page in `src/alphaprint/dashboard/`, with five pages:

- **Paper account:** the account's value against Nifty; every stock held, with a plain-English reason for the buy; orders waiting for the next open; finished trades with profit, days held and why each was bought and sold; a log of every buy and sell.
- **Today's signals:** the latest evening run's buy signals, sells and blocked stocks.
- **Backtest:** 2020–26 growth against Nifty and equal weight, year by year, the "is it luck?" stress and placebo chart, and per-signal profit.
- **Research:** every idea tested, its verdict, and the full reports.
- **Evening reports:** each run's result and summary.

**Read-only:** the stores are only ever opened read-only. While the evening run writes, the page says so instead of failing.

**Backtest page:** it reads a saved snapshot. Refresh it after a new full run:

```bash
uv run alphaprint dashboard snapshot --store data/research/full.duckdb --signals-run full1 --end 2026-12-24
```

## Quick start

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
uv run alphaprint --help
```

Data is stored in a local DuckDB file (`data/store.duckdb` by default; set `ALPHAPRINT_STORE`
to change it). Raw downloads are cached under `data/raw/`, which is never committed.

## Layout

```
src/alphaprint/
  core/       store, data contracts, polite HTTP client, time helpers
  engine/     market data and filings collectors
  signals/    signal definitions and registry
  backtest/   costs, tax, engine, metrics, event study, paper ledger
  dashboard/  local web dashboard (read-only) and backtest snapshot
  crypto/     crypto collectors, signals and backtest
docs/         architecture, contracts and per-workstream notes
reports/      research behind the signals
```

## Data sources and etiquette

Collectors pace requests (NSE at one request every 3 seconds across all processes), never
bypass logins or CAPTCHAs, and keep raw files local. Exchange data is subject to each
exchange's terms of use; raw data is not redistributed in this repository (tests use a few small recorded samples).
