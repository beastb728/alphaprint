#!/usr/bin/env bash
# Evening paper-trading run, started by the systemd user timer (deploy/systemd).
# Picks the trading day to process: today after 21:00 IST, otherwise the previous
# weekday (a catch-up after the laptop was asleep or off). Holidays are skipped
# by `alphaprint daily run` itself; a missed day's signals are caught up by the
# next run (up to 30 days back).
set -uo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
log=data/reports/daily/cron.log
mkdir -p "$(dirname "$log")"
exec >>"$log" 2>&1

now_day=$(TZ=Asia/Kolkata date +%F)
hour=$(TZ=Asia/Kolkata date +%H)
day=$now_day
if [ "$((10#$hour))" -lt 21 ]; then day=$(date -d "$day -1 day" +%F); fi
while [ "$(date -d "$day" +%u)" -gt 5 ]; do day=$(date -d "$day -1 day" +%F); done

echo "=== $(TZ=Asia/Kolkata date '+%F %T') IST: daily run for $day"
# The backfill holds the filings store: a run now would step the paper book
# without filings signals, and those days are never replayed. Wait for it.
if pgrep -f "filings backfill" >/dev/null; then
  echo "filings backfill still running: skipped, the next run catches up"
  exit 0
fi
uv run alphaprint daily run --date "$day"
echo "exit $?"
