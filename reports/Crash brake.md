# Crash brake for S1 (27 December 2026)

**Verdict: no improvement. Don't add a crash brake to S1.** None of the 41 variants beats the
baseline on the 2024–26 holdout once its rule is picked on 2020–23. The rule that wins on 2020–23
(skip S1 entries when the Nifty 500 is down more than 3% over 20 days) earns 7.1% a year in
2024–26, against 10.7% for the baseline. It trims the holdout drawdown from −27.8% to −23.1%,
and its holdout Sharpe falls from 0.59 to 0.50. Every brake that cuts drawdown a lot also cuts
CAGR by about as much or more.

**Why:** S1 trades entered while the market is falling do as well as the others, or better.
Insiders buying into a falling market is part of the signal. A brake throws away those entries.
It doesn't protect the positions already held when a fall begins, and those positions cause
the drawdown.

## Setup

- **Store:** `data/research/full.duckdb`, read-only.
- **Signals:** run `full1` (S1 entries, S2 entries, and the S3–S6 vetoes and exits).
- **Period:** 2020-01-01 to 2026-12-24, starting at ₹10 lakh, after costs and tax.
- **Engine settings:** the defaults (20 positions, 10% each).
- **Baseline:** reproduces 23.0% for the full period, 33.2% for 2020–23 and 10.7% for 2024–26,
  with a max drawdown of −27.8%.

**Index data:** NIFTY 50, NIFTY 500, NIFTY SMLCAP 250 and NIFTY MIDCAP 150 from `prices_daily`
(series IDX).
- The store's index history starts in January 2020, too late for a 200-day average or a 52-week
  high. So 2018–19 closes were fetched from NSE's index-history API
  (`fetch_index.py`, saved to `data/research/crash_brake/index_pre2020.parquet`).
- Every rule is therefore fully warmed up when S1's first signal arrives (1 April 2020).
- S1 has no signals before April 2020, so the Covid crash itself is not in the test, only the
  rebound that followed it.

**Timing:** the brake state for a given open uses index closes up to the previous trading day
only.

**Modes:**
- **skip:** drop each S1 `long_entry` whose fill open falls while the brake is on. The entry is
  lost, not delayed. S2 entries and all vetoes are unchanged.
- **thr g:** a market-wide engine throttle (the S8 mechanism: a `throttle` row with no ISIN)
  caps gross exposure at g × equity while the brake is on. It trims holdings pro rata and sizes
  new entries down. `thr0` means going to cash.
- **skip+thr0.5:** both of the above.

**Rules** (`brake.py`; thresholds are swept, not tuned to one value):

| Rule | Brake on when |
|---|---|
| `ma:IDX:N` | the index closes below its N-day average |
| `dd:IDX:X` | the index is more than X% below its 252-day high |
| `ret:IDX:20:Y` | the index's 20-day return is worse than −Y% |
| `rel:N` | the SMLCAP 250 / NIFTY 50 ratio is below its N-day average (small-cap breadth) |

**Metrics:**
- **Sharpe:** daily equity returns, annualised, with a risk-free rate of 0.
- **Worst yr:** the worst calendar year in each period. 2026 runs to 24 December.
- **S1 entries braked:** S1 signals whose fill day fell while the brake was on. Under skip modes
  these are the dropped entries.
- **2020–23 vs 2024–26:** the split is at 29 December 2023.

## Results

The number in brackets is the change in CAGR against the baseline.

| Rule | Mode | Brake on 20–23 / 24–26 | S1 entries braked 20–23 / 24–26 | CAGR full | CAGR 20–23 | Max DD 20–23 | Sharpe 20–23 | Worst yr 20–23 | CAGR 24–26 | Max DD 24–26 | Sharpe 24–26 | Worst yr 24–26 | Max DD full |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `none` | — | 0% / 0% | 0 / 0 | 23.0% | 33.2% (+0.0) | -25.7% | 1.70 | +7.6 (2022) | 10.7% (+0.0) | -27.8% | 0.59 | -2.0 (2025) | -27.8% |
| `ma:N50:100` | skip | 29% / 37% | 119 / 140 | 15.9% | 24.1% (-9.1) | -16.1% | 1.52 | -1.1 (2022) | 5.7% (-5.0) | -16.1% | 0.47 | -11.3 (2026) | -16.1% |
| `ma:N50:200` | skip | 20% / 34% | 77 / 132 | 14.4% | 25.4% (-7.8) | -19.3% | 1.46 | -1.0 (2022) | 1.2% (-9.5) | -24.1% | 0.15 | -9.4 (2026) | -24.1% |
| `ma:N500:50` | skip | 30% / 35% | 142 / 141 | 18.5% | 26.4% (-6.8) | -17.5% | 1.66 | -4.8 (2022) | 8.7% (-2.0) | -13.7% | 0.69 | +0.5 (2026) | -17.5% |
| `ma:N500:100` | skip | 27% / 34% | 116 / 138 | 15.2% | 24.2% (-9.0) | -17.4% | 1.51 | -1.0 (2022) | 4.2% (-6.5) | -17.5% | 0.38 | -7.3 (2026) | -17.5% |
| `ma:N500:200` | skip | 21% / 28% | 80 / 107 | 14.2% | 25.4% (-7.8) | -19.3% | 1.46 | -1.6 (2022) | 0.7% (-10.0) | -27.0% | 0.13 | -12.1 (2025) | -27.0% |
| `ma:SC250:50` | skip | 27% / 38% | 122 / 156 | 17.9% | 25.2% (-8.0) | -17.5% | 1.57 | -2.1 (2022) | 8.9% (-1.8) | -13.9% | 0.72 | +2.5 (2025) | -17.5% |
| `ma:SC250:100` | skip | 25% / 38% | 109 / 144 | 18.1% | 24.2% (-9.0) | -17.4% | 1.50 | -1.1 (2022) | 10.4% (-0.3) | -11.9% | 0.80 | -4.2 (2025) | -17.4% |
| `ma:SC250:200` | skip | 25% / 24% | 86 / 86 | 15.8% | 23.6% (-9.6) | -21.0% | 1.39 | -6.5 (2022) | 6.1% (-4.6) | -24.0% | 0.46 | -14.6 (2025) | -24.0% |
| `dd:N500:5` | skip | 40% / 41% | 166 / 154 | 13.2% | 20.1% (-13.1) | -13.9% | 1.43 | -0.3 (2022) | 4.6% (-6.1) | -20.7% | 0.40 | -4.1 (2026) | -20.7% |
| `dd:N500:10` | skip | 18% / 13% | 68 / 59 | 18.1% | 26.3% (-6.9) | -19.3% | 1.50 | -1.6 (2022) | 7.9% (-2.8) | -29.9% | 0.53 | -10.3 (2025) | -29.9% |
| `dd:N500:15` | skip | 9% / 3% | 21 / 21 | 20.8% | 30.6% (-2.6) | -25.5% | 1.62 | +4.3 (2022) | 8.7% (-2.0) | -30.3% | 0.54 | -8.3 (2025) | -30.3% |
| `dd:N500:20` | skip | 5% / 0% | 4 / 0 | 22.7% | 32.5% (-0.7) | -25.7% | 1.67 | +7.6 (2022) | 10.7% (+0.0) | -27.8% | 0.59 | -2.0 (2025) | -27.8% |
| `dd:SC250:10` | skip | 31% / 25% | 119 / 90 | 15.9% | 23.5% (-9.7) | -23.0% | 1.46 | -12.5 (2022) | 6.5% (-4.2) | -25.1% | 0.49 | -11.5 (2025) | -25.1% |
| `dd:SC250:15` | skip | 17% / 11% | 49 / 56 | 18.4% | 28.9% (-4.3) | -19.7% | 1.59 | -1.0 (2022) | 5.8% (-4.9) | -30.4% | 0.42 | -12.9 (2025) | -30.4% |
| `dd:SC250:20` | skip | 11% / 4% | 23 / 24 | 20.8% | 30.7% (-2.5) | -25.7% | 1.62 | +4.5 (2022) | 8.6% (-2.1) | -30.5% | 0.53 | -8.6 (2025) | -30.5% |
| `dd:SC250:25` | skip | 7% / 0% | 10 / 1 | 22.3% | 31.8% (-1.4) | -25.7% | 1.65 | +9.1 (2022) | 10.7% (+0.0) | -27.8% | 0.59 | -2.0 (2025) | -27.8% |
| `dd:SC250:30` | skip | 5% / 0% | 5 / 0 | 22.4% | 31.9% (-1.3) | -25.7% | 1.65 | +7.6 (2022) | 10.7% (+0.0) | -27.8% | 0.59 | -2.0 (2025) | -27.8% |
| `ret:N500:20:3` | skip | 16% / 17% | 76 / 80 | 21.9% | 34.3% (+1.1) | -22.3% | 1.89 | +2.9 (2022) | 7.1% (-3.6) | -23.1% | 0.50 | -4.9 (2025) | -23.1% |
| `ret:N500:20:5` | skip | 7% / 8% | 30 / 38 | 21.8% | 33.1% (-0.1) | -23.5% | 1.76 | +9.7 (2022) | 8.2% (-2.5) | -24.5% | 0.52 | -4.0 (2025) | -24.5% |
| `ret:N500:20:8` | skip | 4% / 2% | 10 / 11 | 23.5% | 33.3% (+0.1) | -25.5% | 1.71 | +9.1 (2022) | 11.5% (+0.8) | -27.1% | 0.63 | -2.0 (2025) | -27.1% |
| `ret:SC250:20:5` | skip | 9% / 15% | 48 / 75 | 19.9% | 30.6% (-2.6) | -22.5% | 1.71 | +2.4 (2022) | 7.0% (-3.7) | -23.4% | 0.49 | -4.2 (2025) | -23.4% |
| `ret:SC250:20:8` | skip | 6% / 6% | 26 / 28 | 22.4% | 33.2% (+0.0) | -24.4% | 1.75 | +8.6 (2022) | 9.3% (-1.4) | -28.6% | 0.56 | -6.0 (2025) | -28.6% |
| `ret:SC250:20:12` | skip | 4% / 1% | 8 / 7 | 23.5% | 34.1% (+0.9) | -24.2% | 1.74 | +12.4 (2022) | 10.6% (-0.1) | -27.7% | 0.60 | -2.1 (2025) | -27.7% |
| `rel:50` | skip | 34% / 43% | 164 / 168 | 18.2% | 24.0% (-9.2) | -16.8% | 1.67 | -3.5 (2022) | 10.9% (+0.2) | -16.7% | 0.77 | -3.3 (2025) | -16.8% |
| `rel:100` | skip | 36% / 39% | 160 / 147 | 17.6% | 24.0% (-9.2) | -16.7% | 1.66 | -2.9 (2022) | 9.5% (-1.2) | -18.1% | 0.70 | -8.8 (2025) | -18.1% |
| `rel:200` | skip | 36% / 38% | 140 / 147 | 16.5% | 24.6% (-8.6) | -17.6% | 1.60 | -8.6 (2022) | 6.5% (-4.2) | -21.4% | 0.50 | -15.9 (2025) | -21.4% |
| `ma:SC250:200&dd:SC250:10` | skip | 23% / 22% | 83 / 82 | 15.6% | 23.9% (-9.3) | -21.0% | 1.40 | -6.5 (2022) | 5.4% (-5.3) | -27.0% | 0.42 | -14.5 (2025) | -27.0% |
| `ma:N500:200&ret:N500:20:3` | skip | 9% / 13% | 45 / 66 | 20.8% | 32.9% (-0.3) | -23.0% | 1.75 | +2.7 (2022) | 6.4% (-4.3) | -24.9% | 0.45 | -8.7 (2025) | -24.9% |
| `ma:N500:200|dd:SC250:20` | skip | 21% / 28% | 80 / 107 | 14.2% | 25.4% (-7.8) | -19.3% | 1.46 | -1.6 (2022) | 0.7% (-10.0) | -27.0% | 0.13 | -12.1 (2025) | -27.0% |
| `ma:N500:200` | thr0.5 | 21% / 28% | 80 / 107 | 18.9% | 29.4% (-3.8) | -18.4% | 1.67 | +4.5 (2022) | 6.2% (-4.5) | -23.6% | 0.47 | -4.3 (2025) | -23.6% |
| `ma:N500:200` | thr0 | 21% / 28% | 80 / 107 | 14.4% | 25.5% (-7.7) | -16.7% | 1.57 | +3.1 (2022) | 1.2% (-9.5) | -21.4% | 0.16 | -11.3 (2026) | -21.4% |
| `ma:N500:200` | skip+thr0.5 | 21% / 28% | 80 / 107 | 14.8% | 25.9% (-7.3) | -15.8% | 1.53 | +1.6 (2022) | 1.6% (-9.1) | -24.7% | 0.19 | -8.2 (2025) | -24.7% |
| `ma:SC250:200` | thr0.5 | 25% / 24% | 86 / 86 | 19.3% | 27.5% (-5.7) | -20.4% | 1.62 | -4.0 (2022) | 9.1% (-1.6) | -20.8% | 0.62 | -6.5 (2025) | -20.8% |
| `ma:SC250:200` | thr0 | 25% / 24% | 86 / 86 | 15.4% | 20.8% (-12.4) | -23.1% | 1.37 | -18.2 (2022) | 8.6% (-2.1) | -14.8% | 0.66 | -9.6 (2025) | -23.1% |
| `ma:SC250:200` | skip+thr0.5 | 25% / 24% | 86 / 86 | 16.1% | 23.8% (-9.4) | -19.3% | 1.46 | -7.7 (2022) | 6.4% (-4.3) | -21.6% | 0.50 | -12.3 (2025) | -21.6% |
| `dd:N500:10` | thr0.5 | 18% / 13% | 68 / 59 | 18.3% | 27.7% (-5.5) | -20.9% | 1.58 | +2.4 (2022) | 6.8% (-3.9) | -25.7% | 0.49 | -5.4 (2025) | -25.7% |
| `dd:N500:10` | thr0 | 18% / 13% | 68 / 59 | 14.6% | 21.7% (-11.5) | -20.8% | 1.36 | -4.5 (2022) | 5.8% (-4.9) | -23.9% | 0.46 | -1.8 (2025) | -23.9% |
| `dd:N500:10` | skip+thr0.5 | 18% / 13% | 68 / 59 | 16.7% | 24.5% (-8.7) | -18.8% | 1.45 | -1.7 (2022) | 6.9% (-3.8) | -27.9% | 0.51 | -8.3 (2025) | -27.9% |
| `dd:SC250:20` | thr0.5 | 11% / 4% | 23 / 24 | 19.6% | 30.8% (-2.4) | -23.3% | 1.66 | +1.3 (2022) | 6.0% (-4.7) | -29.4% | 0.42 | -10.0 (2025) | -29.4% |
| `dd:SC250:20` | thr0 | 11% / 4% | 23 / 24 | 15.3% | 26.5% (-6.7) | -23.9% | 1.49 | -8.3 (2022) | 1.8% (-8.9) | -34.3% | 0.19 | -17.2 (2025) | -34.3% |
| `dd:SC250:20` | skip+thr0.5 | 11% / 4% | 23 / 24 | 19.1% | 29.6% (-3.6) | -23.4% | 1.62 | -0.1 (2022) | 6.4% (-4.3) | -28.7% | 0.43 | -9.1 (2025) | -28.7% |

## Reading the grid

**On 2020–23, the selection period**, almost every brake loses CAGR, often 7–10 points. The
drawdown reductions are real but bought dearly.
- **Moving-average rules** (Nifty 50, Nifty 500 or small-cap, 50 to 200 days) cut the 2020–23
  drawdown from −25.7% to between −16% and −21%.
- But they also cut CAGR from 33.2% to 23–26%, and all of them lower Sharpe.

Only the short-term-fall rules come close to neutral:
- **Nifty 500 20-day return below −3%:** CAGR 34.3%, max drawdown −22.3%, Sharpe 1.89 against
  1.70.
- Its neighbours are flat: −5% gives 33.1% and −8% gives 33.3%.
- The small-cap version is also flat at −8% and −12%.

**The 2024–26 holdout:**
- The 2020–23 pick (`ret:N500:20:3`) drops to 7.1% against 10.7%, with a max drawdown of
  −23.1% against −27.8% and a Sharpe of 0.50 against 0.59.
- Its neighbours either lose return (−5%: 8.2%) or do nothing (−8%: 11.5%, but it skips only
  11 entries in three years, which is noise).
- **The 2025–26 small-cap fall:** drawdown-from-high rules (`dd:N500:10/15`, `dd:SC250:15/20`)
  make the holdout drawdown *worse* (−30% against −27.8%). They switch on late, skip the
  rebound entries, and leave the held book untouched.

**Rules that did well in the holdout lost in 2020–23**, so they would never have been chosen:
- The fast small-cap trend rules, `ma:SC250:100` and `ma:SC250:50`, cut the holdout drawdown to
  −12% to −14% and raise the holdout Sharpe to 0.72–0.80.
- `rel:50` does the same, with a holdout drawdown of −16.7% and a Sharpe of 0.77.
- But all of them lose 8–9 CAGR points in 2020–23. Picking them now would be fitting to the one
  2025 small-cap fall.

**Throttle instead of skip:**
- `thr0.5` costs less than skipping on the same rule: 2–6 points in 2020–23.
- It still lowers the holdout CAGR in all four rules tested (−1.6 to −4.7 points).
- Moving fully to cash (`thr0`) is worse than the half throttle in both periods.
- Combining skip and throttle is no better than either alone.

**Trade-level check** (`diag.py`, `diag.json`; baseline S1 round trips, tagged by whether the
brake was on at entry):

| Brake at entry | Period | Brake off: n, mean return | Brake on: n, mean return |
|---|---|---|---|
| Nifty 500 below its 200-day average | 2020–23 | 198, +11.7% | 46, +13.8% |
| | 2024–26 | 145, +1.3% | 65, **+11.5%** |
| Small-cap index below its 200-day average | 2020–23 | 191, +11.6% | 53, +13.9% |
| | 2024–26 | 157, +3.0% | 53, **+8.8%** |
| Nifty 500 more than 10% below its high | 2020–23 | 205, +11.8% | 39, +13.6% |
| | 2024–26 | 178, +3.6% | 32, **+9.2%** |
| Nifty 500 down more than 5% in 20 days | 2020–23 | 225, +12.7% | 19, +4.2% |
| | 2024–26 | 190, +4.0% | 20, **+8.7%** |

S1 entries made in weak markets are, if anything, S1's best trades: insiders buying when
prices are depressed, followed by the market's recovery. Only the sharp-20-day-fall bucket
looked bad in 2020–23 (19 trades), and it reversed in the holdout.

## What would help instead (not tested here)

The −27.8% drawdown (September 2025 to March 2026) comes from positions held through the
small-cap fall, not from new entries made during it. If a brake is wanted later, look at the
*held book* (for example, a per-position stop or a shorter hold in a falling market), not at
blocking new entries. No such rule was tested here, so none is recommended.

## Reproduce

```bash
uv run python research/crash_brake/fetch_index.py   # once; NSE index closes for 2018–19
research/crash_brake/run.sh baseline none skip       # one backtest (about 35 s, peak 4.2 GB)
research/crash_brake/grid.sh                         # all 41 variants, one at a time
uv run python research/crash_brake/table.py          # the table above
```

**Memory:** one backtest now peaks at about 4.2 GB RSS. Under the suggested `MemoryMax=3500M`
cap it is OOM-killed, including the unchanged `research/s1_stress/bt.py`. `run.sh` uses
`MemoryMax=5000M`.
