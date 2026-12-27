#!/usr/bin/env bash
# Runs the exit-rule grid one backtest at a time (each peaks ~4.2 GB).
cd "$(dirname "$0")/../.."
run() { systemd-run --user --scope -q -p MemoryMax=5G -p MemorySwapMax=0 \
          -E ALPHAPRINT_DUCKDB_MEMORY=1500MB uv run python research/exits/run.py "$@"; }

for h in 20 30 40 50 80; do run "hold$h" hold=$h; done
for s in 0.10 0.20 0.25; do run "stop$s" stop=$s; done
for tr in 0.15 0.20 0.25; do run "trail$tr" trail=$tr; done
run "hold40+stop0.15" hold=40 stop=0.15
run "hold40+trail0.20" hold=40 trail=0.20
echo GRID DONE
