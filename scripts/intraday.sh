#!/usr/bin/env bash
# Intraday paper account: nightly archive + evening replay. Started by the systemd user timer
# alphaprint-intraday.timer (deploy/systemd). Kept apart from S1's scripts/daily.sh.
# The market and filings stores belong to S1's routine: while `alphaprint daily run` is going
# they are not opened at all (bars are still archived; context is copied the next night).
set -uo pipefail
cd "$(dirname "$0")/.."
export PATH="$HOME/.local/bin:$PATH"
log=data/reports/intraday/cron.log
mkdir -p "$(dirname "$log")"
exec >>"$log" 2>&1

echo "=== $(TZ=Asia/Kolkata date '+%F %T') IST: intraday archive + replay"
context=--context
if pgrep -f "alphaprint daily run" >/dev/null || pgrep -f "filings backfill" >/dev/null; then
  echo "S1 routine running: market/filings context skipped tonight"
  context=--no-context
fi
# A late catch-up run (laptop woke after 21:20) stays clear of S1's 21:30 start as well.
hm=$(TZ=Asia/Kolkata date +%H%M)
if [ "$((10#$hm))" -ge 2120 ]; then
  echo "after 21:20 IST: market/filings context skipped tonight"
  context=--no-context
fi
uv run python -m alphaprint.intraday.cli archive "$context"
echo "archive exit $?"
uv run python -m alphaprint.intraday.cli replay
echo "replay exit $?"
