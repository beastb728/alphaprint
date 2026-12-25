# Coordinator log

## 2026-12-25: shared-code fixes after Phase 1 reports

Done in `alphaprint.core` (all tests and ruff pass):

| Request (from) | Fix |
|---|---|
| Writes fail after `trading_days` / `counts` / `last_fetch` on duckdb 2.0.1 (signals, filings, crypto) | `store.py` reads single values with `fetchall()` via `Store._scalar`; no `fetchone()` left |
| `alphaprint snapshot` writes to the source store (signals) | Opens the source `read_only=True` |
| Trading calendar holes inside the loaded range (signals) | `trading_days` fills gaps of more than 5 weekdays with weekdays and skips NSE holidays from `mkt_holidays` |
| NSE warm-up timeout escapes retries (market data) | Warm-up runs inside the retry loop; network errors become `FetchError` |
| `Fetcher.post` (filings) | Added, with the same pacing and retries |
| Missing hosts: `nseindia.in`, `nsearchives.nseindia.in`, `crisilratings.com` (filings) | Added to `DEFAULT_INTERVALS`; `nseindia.in` sessions are warmed on their own home page |
| Cross-process pacing (market data) | `Fetcher` paces per host across all processes via lock files in `data/locks/` (`ALPHAPRINT_LOCK_DIR`) |
| Declare `pypdfium2` (market data) | Added to `pyproject.toml` |
| Crypto throttle could cut equity exposure (crypto) | `SignalOutput.asset_class` (`in_equity` default, `crypto`); `signals.asset_class` column (schema v2, auto-migrates); `Store.signals(asset_classes=...)`; backtest `normalise_signals` keeps `in_equity` by default; crypto S7/S8 now tag `crypto` |
| `EventType.TOKEN_UNLOCK` (crypto) | Added with payload `token, category, amount, pct_supply, superseded_on` |
| `next_open` is NSE-only (crypto) | Noted in ARCHITECTURE.md: crypto fills at the next UTC daily candle open |

Workarounds that can now be removed (optional, each workstream's own code):
- market data: `common._get_with_network_retry`, `common.shared_pace` (core pacing covers it)
- filings: `FilingsFetcher.post`, most of `EXTRA_INTERVALS`, the `SELECT 1` drain after `last_fetch`
- signals: the `SELECT 1` drain and the weekday hole fill
- crypto: could also load `unlocks.csv` into `events` as `token_unlock`

Not done yet:
- `Store.securities()` accessor and market cap per security (signals). Market data has
  `mkt_market_cap` only from February 2024; a free source for 2020–2024 shares outstanding is
  still needed.
- A stable security id across ISIN changes (market data); `link_isins` keeps adjusted prices
  continuous meanwhile.
- HTTP headers in `fetch_log` (market data); raw `.headers.json` files cover it.
- S3 should treat only upward stage changes as new vetoes and skip `source_switch` events
  (market data's note for signals).
