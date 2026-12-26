# Workstream status: daily routine

Owner: the daily workstream. Contracts: docs/ARCHITECTURE.md.

## What works

One command runs the evening routine:

```bash
uv run alphaprint daily run [--date YYYY-MM-DD] [--dry-run] [--account default]
uv run alphaprint daily status [--n 5]
```

All in `src/alphaprint/daily/`. Tests: `uv run pytest tests/daily` (28 tests with fake collectors,
fake stores and a fake Telegram; no network, never the real stores). Lint:
`uv run ruff check src/alphaprint/daily tests/daily`.

| Module | What it does |
|---|---|
| `config.py` | Store paths, reports folder and Telegram settings from the environment and the `.env` file. |
| `runner.py` | The steps, failure handling, trading-day check, run lock, `runs.jsonl` record. |
| `sync.py` | Mirrors the market and filings dev stores into the working store (read-only ATTACH). |
| `summary.py` | The markdown summary. |
| `telegram.py` | Bot API `sendMessage`, plain text, split into chunks under 4,096 characters. |
| `cli.py` | `daily run`, `daily status`. |

### What `daily run` does, in order

1. **Trading-day check.** `Store.trading_days` on the market store, which falls back to weekdays
   minus `mkt_holidays` after the last loaded bar. If the day isn't a trading day, nothing runs: the
   routine records the skip in `runs.jsonl` and sends no report.
2. **Collectors**, each as a subprocess (`alphaprint ...`) against its owner's store with
   `ALPHAPRINT_STORE` set, its full output saved to `data/reports/daily/logs/`:
   - `engine market daily --store <market> --days N`. N is 7, or wider for a back-dated `--date`,
     because market daily works back from today.
   - `engine filings daily --store <filings>`. This is skipped while a `filings backfill` process
     is alive (`pgrep -f "filings backfill"`), because the backfill holds that store.
   - `crypto collect --store <crypto>`.
   The summary reports what each collector added as row-count changes per table.
3. **Mirror** (dev stores only). Market and filings tables are copied into the working store:
   - Market owns `prices_daily`, `securities`, `symbol_history` and `corporate_actions`. Prices
     are refreshed from 21 days before the last bar; the other three tables are small and copied
     whole.
   - Each store's `events` are replaced by `source`.
   - Other tables (`mkt_*`, filings reference tables) are copied whole by the store that first
     brought them.
   - The source stores are attached `READ_ONLY` and never written. The step takes about 5 s on
     the real market store.
   - When the stores are merged (see Stores), this step is skipped.
4. **Signals**: `alphaprint.signals.registry.run_signals` on the working store, written with run
   id `daily-YYYYMMDD`. A re-run replaces that run id's rows.
   - Range: from the day after the last paper step through the run day. A held or missed day is
     caught up this way, up to 30 days back.
   - Before the first paper step, the range starts 120 days back, so the paper ledger sees vetoes
     that are still active.
5. **Paper step**: `alphaprint.backtest.paper.paper_step(work, day, signals_run="daily-YYYYMMDD")`.
   It is idempotent: a re-run of the same day changes nothing. It uses the `BacktestConfig` defaults,
   the same as `backtest paper-step`.
6. **Summary**:
   - Written to `data/reports/daily/YYYY-MM-DD.md`. It covers failures first, then each step,
     rows collected, signals dated that day (code, kind, symbol, reason), and the paper book:
     equity, cash, change since the last step and since the start, fills, and open positions
     with P&L before costs.
   - Sent to Telegram when a token is set.
   - Recorded in `data/reports/daily/runs.jsonl` for `daily status`.
   - It reports data only and never says what to buy or sell.

Exit code: 0 when no step failed, 1 when any step failed, 2 when another run holds the lock.

### When a step fails

The routine logs a failed step, reports it in the summary, and carries on:

- A failed collector doesn't stop the others.
- A failed mirror leaves the working store as it was, and signals still run.
- An exception in signals or the paper step becomes a failed step, with its traceback in
  `runs.jsonl`.
- **The paper step is held** when collection or mirroring of market or filings fails, or when the
  signals step fails. Recording a day without its data would lose that day's signals for good,
  because paper steps only move forward and are idempotent. The next run catches the held day up
  (see step 4).
- A crypto failure doesn't hold the paper step, which is equity only.
- The filings collector being skipped for the running backfill doesn't hold the paper step
  either. Filings signals for those days arrive only once the backfill is done; see Known gaps.

### `--dry-run`

A dry run:

- runs no collectors (it prints the commands it would run);
- copies the working store to a temporary file and runs the mirror, signals and paper step on that
  copy;
- prints the summary to stdout;
- writes no report file and no `runs.jsonl` line, and sends nothing to Telegram.

The configured stores are only opened read-only.

## Stores

Until the coordinator merges the dev stores, each collector writes its owner's dev store. Signals
and the paper ledger need prices, events and signals in one file, so they run in this workstream's
working store, `data/dev/daily.duckdb`, which the mirror step fills.

| Setting | Default |
|---|---|
| `ALPHAPRINT_DAILY_STORE` | unset. Set it to `data/store.duckdb` after the merge and every step uses that one file (the mirror is skipped). |
| `ALPHAPRINT_DAILY_MARKET_STORE` | `data/dev/market.duckdb` |
| `ALPHAPRINT_DAILY_FILINGS_STORE` | `data/dev/filings.duckdb` |
| `ALPHAPRINT_DAILY_CRYPTO_STORE` | `data/dev/crypto.duckdb` |
| `ALPHAPRINT_DAILY_WORK_STORE` | `data/dev/daily.duckdb` (signals `daily-*` and `bt_paper_*`) |
| `ALPHAPRINT_DAILY_REPORTS` | `data/reports/daily` |

A per-store variable beats `ALPHAPRINT_DAILY_STORE`. Settings come from the environment or from
`.env` at the project root, and the environment wins.

## Telegram setup

1. In Telegram, open a chat with **@BotFather**, send `/newbot`, and pick a name and a username
   ending in `bot`. BotFather replies with the bot token. Keep it to yourself: don't paste it into
   a chat with anyone, Claude included, or into a file that git tracks.
2. Open a chat with your new bot and send it any message, for example `/start`. Bots can't write to
   you first.
3. Find your chat id by opening this URL in a browser, with your token in place of `<TOKEN>`:
   `https://api.telegram.org/bot<TOKEN>/getUpdates`. The id is `"chat":{"id":123456789,...}`.
4. Put both values in `.env` at the project root. It is git-ignored; check with
   `git check-ignore .env`.

   ```bash
   ALPHAPRINT_TELEGRAM_TOKEN=123456:ABC...
   ALPHAPRINT_TELEGRAM_CHAT_ID=123456789
   ```

   Then run `chmod 600 .env`.
5. Test it with `uv run alphaprint daily run`. A dry run never sends. The summary's last lines say
   `Telegram: sent (1 message)`, or why the message wasn't sent.

If no token is set, the routine still runs, skips sending, and says so in the summary.
Telegram errors are reported without the token.

## Schedule (systemd user timer)

Paper trading has been switched on since 2026-12-26. A systemd user timer runs `scripts/daily.sh` at 21:30 IST on weekdays:

```bash
ln -sf $PWD/deploy/systemd/alphaprint-daily.service $PWD/deploy/systemd/alphaprint-daily.timer ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now alphaprint-daily.timer
systemctl --user list-timers alphaprint-daily.timer   # next run
uv run alphaprint daily status                        # last run
```

What the timer and script do:

- **Catches up missed runs.** `Persistent=true` makes the timer run once when the laptop wakes or boots if 21:30 was missed. The script then works out which day to process:
  - After 21:00 IST it processes today.
  - Before 21:00 it processes the previous weekday.
  - Holidays are skipped by `daily run` itself.
  - The signals of any other missed day are caught up by the next run (step 4).
- **Waits for the backfill.** The script skips the run while a `filings backfill` process is alive. A paper step taken without filings would lose that day's S1 and S2 signals for good.
- **Caps memory.** The service is capped at 5 GB (`MemoryMax`, no swap).
- **Logs.** Output is appended to `data/reports/daily/cron.log`, and the reports stay in `data/reports/daily/`.
- **Needs you logged in.** The timer runs only while you are logged in, and the laptop must be awake at 21:30 or catch up later. `loginctl enable-linger` would let it run without a login.

Cron (`CRON_TZ=Asia/Kolkata`, `30 21 * * 1-5 .../scripts/daily.sh`) works too, but it doesn't catch up runs missed while the laptop is asleep.

## Runs on snapshot copies

On 2026-12-26 at 00:45 IST, I ran a dry run against copies of the dev stores, made with
`alphaprint snapshot`. The filings store wasn't opened, because its backfill is running.

```bash
S=<scratch>/snap
ALPHAPRINT_DAILY_MARKET_STORE=$S/market.duckdb ALPHAPRINT_DAILY_FILINGS_STORE=$S/filings.duckdb \
ALPHAPRINT_DAILY_CRYPTO_STORE=$S/crypto.duckdb ALPHAPRINT_DAILY_WORK_STORE=$S/daily.duckdb \
ALPHAPRINT_DAILY_REPORTS=$S/reports uv run alphaprint daily run --date 2026-12-24 --dry-run
```

Result, in 37 s:

| Step | Result |
|---|---|
| Collectors | skipped (dry run) |
| Mirror, market | 4.07M price rows and 181k events, in 5 s |
| Mirror, filings | skipped (backfill running) |
| Signals | run `daily-20261224`, as_of 2026-08-26 .. 2026-12-24 (first step, so 120 days back), 28 s: 5,194 signals, 64 dated 2026-12-24 (S3 veto 45, S4 veto 2, S9 veto 17) |
| Paper step | 1 s: processed 2026-12-24, no fills, equity ₹1,000,000 |

There were no long entries, because the filings events that S1 and S2 need weren't in the copy.

## Known gaps

- **Collectors have no `--date`.** They collect up to today: market daily looks back `--days`, and
  filings and crypto look back over their own recent windows. A back-dated `daily run --date`
  re-runs signals and the paper step for that date, but can only re-collect what those windows
  still cover. The paper step refuses dates before its last step.
- **Filings while the backfill runs.** The filings collector and mirror are skipped, so the
  working store has no filings events until the backfill ends. Paper steps taken meanwhile have no
  S1, S2, S5 or S6 signals, and those days aren't replayed later. Start the paper book after the
  backfill finishes and the first full mirror, or rebuild it then (delete the `bt_paper_*` rows of
  the account in `data/dev/daily.duckdb`).
- **Crypto signals.** The routine runs `crypto collect` but not `crypto signals` (S7, S8), and the
  paper ledger is equity only.
- **Mirror of old prices.** The mirror refreshes prices from 21 days back. A re-parse of older
  market history reaches the working store only after the merge, or after you delete
  `data/dev/daily.duckdb` (the next run copies everything).

## Changes outside this workstream's files

- `src/alphaprint/cli.py`: added `"daily"` to the tuple of auto-mounted sub-commands (as agreed).
- `.gitignore`: added `.env`, so the Telegram token in `.env` can't be committed. Nothing ignored
  it before.

## Requests to coordinator

1. **Merge ownership of the paper ledger.** `core/merge.py` gives `bt_*` tables to
   `backtest.duckdb`. Before the merge, the live paper ledger (`bt_paper_*`) and the `daily-*`
   signal runs are in `data/dev/daily.duckdb`. Please merge `bt_paper_*` from `daily.duckdb`, or
   let `merge` name the owner per prefix. Otherwise the paper history is dropped at the merge.
2. After the merge, set `ALPHAPRINT_DAILY_STORE=data/store.duckdb` in `.env`. That one setting
   switches the routine over.
3. **Optional: a `--date` (or `--end`) option on `engine market daily`, `engine filings daily` and
   `crypto collect`**, so back-dated re-runs collect exactly that day.
