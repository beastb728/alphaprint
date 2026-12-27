"""results.jsonl -> markdown tables (stdout)."""
import json
from pathlib import Path

rows = [json.loads(x) for x in (Path(__file__).parent / "results.jsonl").read_text().splitlines()]
seen, uniq = set(), []
for r in rows[::-1]:  # keep the latest run per label
    if r["label"] not in seen:
        seen.add(r["label"])
        uniq.append(r)
rows = uniq[::-1]
base = next(r for r in rows if r["rule"] == "none")


def worst(r, lo, hi):
    ys = {int(k): v for k, v in r["years"].items() if lo <= int(k) <= hi}
    k = min(ys, key=ys.get)
    return f"{ys[k]:+.1f} ({k})"


print("| Rule | Mode | Brake on 20–23 / 24–26 | S1 entries braked 20–23 / 24–26 | CAGR full "
      "| CAGR 20–23 | Max DD 20–23 | Sharpe 20–23 | Worst yr 20–23 | CAGR 24–26 | Max DD 24–26 "
      "| Sharpe 24–26 | Worst yr 24–26 | Max DD full |")
print("|" + "---|" * 14)
for r in rows:
    d = r["cagr_a"] - base["cagr_a"]
    print(f"| `{r['rule']}` | {r['mode'] if r['rule'] != 'none' else '—'} "
          f"| {r['on_a']:.0f}% / {r['on_b']:.0f}% | {r['braked_s1_a']} / {r['braked_s1_b']} "
          f"| {r['cagr']:.1f}% | {r['cagr_a']:.1f}% ({d:+.1f}) | {r['mdd_a']:.1f}% "
          f"| {r['sharpe_a']:.2f} | {worst(r, 2020, 2023)} "
          f"| {r['cagr_b']:.1f}% ({r['cagr_b'] - base['cagr_b']:+.1f}) | {r['mdd_b']:.1f}% "
          f"| {r['sharpe_b']:.2f} | {worst(r, 2024, 2026)} | {r['mdd']:.1f}% |")
