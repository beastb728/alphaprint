#!/bin/bash
# The full grid, one backtest at a time. Results append to results.jsonl.
cd "$(dirname "$0")" || exit 1
skip_rules=(
  ma:N50:100 ma:N50:200 ma:N500:50 ma:N500:100 ma:N500:200 ma:SC250:50 ma:SC250:100 ma:SC250:200
  dd:N500:5 dd:N500:10 dd:N500:15 dd:N500:20 dd:SC250:10 dd:SC250:15 dd:SC250:20 dd:SC250:25 dd:SC250:30
  ret:N500:20:3 ret:N500:20:5 ret:N500:20:8 ret:SC250:20:5 ret:SC250:20:8 ret:SC250:20:12
  rel:50 rel:100 rel:200
  "ma:SC250:200&dd:SC250:10" "ma:N500:200&ret:N500:20:3" "ma:N500:200|dd:SC250:20"
)
for r in "${skip_rules[@]}"; do ./run.sh "$r skip" "$r" skip 2>&1 | tail -1; done
for r in ma:N500:200 ma:SC250:200 dd:N500:10 dd:SC250:20; do
  for m in thr0.5 thr0 skip+thr0.5; do ./run.sh "$r $m" "$r" "$m" 2>&1 | tail -1; done
done
