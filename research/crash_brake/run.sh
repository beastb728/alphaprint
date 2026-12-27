#!/bin/bash
# Run one crash-brake backtest in a memory-capped scope (peak ~4.2 GB, ~35 s).
cd "$(dirname "$0")/../.." || exit 1
systemd-run --user --scope -q -p MemoryMax=5000M -p MemorySwapMax=0 \
  -E ALPHAPRINT_DUCKDB_MEMORY=1500MB .venv/bin/python research/crash_brake/run.py "$@"
