# Stop-losses and shorter holds: no improvement to S1

**Verdict:** keep S1's 60-session hold with no stop-loss.

Stop-losses, from the buy price or trailing, lower returns in both periods and don't reduce the worst fall. Shorter holds do reduce the worst fall, but they give up a lot of return in 2020–23 and gain nothing in 2024–26.

**Scripts:** `research/exits/` (`run.py`, `grid.sh`). The raw results are in `results.jsonl`.

## How it was tested

- **Starting point:** the full S1–S6 backtest (signals run `full1`, ₹10 lakh, up to 20 stocks at 10% each, next-open fills, Indian charges, slippage and tax). It reproduces the baseline exactly.
- **Stops:** checked on each day's close and sold at the next open, as a person could actually do it.
  - A *stop* sells after a close X% below the buy price.
  - A *trailing stop* sells after a close X% below the best close since buying.
- **Shorter holds:** change S1's hold from 60 sessions.
- **Rule choice:** rules are judged on 2020–23. 2024–26 is the fair test.

| Rule | 2020–26 /yr | 2020–23 /yr | **2024–26 /yr** | Worst fall | Worst fall 2024–26 | 2025 |
|---|---|---|---|---|---|---|
| **S1 as is (60-session hold)** | 23.0% | 33.2% | **10.7%** | −27.8% | −27.8% | −2.0% |
| Hold 20 | 13.6% | 18.1% | 7.7% | −20.0% | −20.0% | −1.9% |
| Hold 30 | 15.6% | 19.6% | 10.4% | −22.5% | −22.5% | −0.6% |
| Hold 40 | 18.5% | 24.8% | 10.6% | −28.4% | −28.4% | −5.9% |
| Hold 50 | 22.0% | 33.1% | 8.7% | −32.6% | −32.6% | −11.2% |
| Hold 80 | 24.7% | 35.6% | 11.5% | −32.4% | −32.4% | −10.0% |
| Stop 10% | 20.9% | 31.7% | 7.9% | −26.6% | −24.1% | −2.6% |
| Stop 15% | 19.8% | 30.5% | 6.9% | −28.9% | −28.9% | −6.6% |
| Stop 20% | 22.0% | 33.0% | 8.7% | −27.7% | −27.7% | −4.1% |
| Stop 25% | 23.7% | 34.4% | 10.7% | −27.5% | −27.5% | −0.6% |
| Trailing 15% | 19.2% | 30.1% | 6.1% | −31.2% | −31.2% | −10.5% |
| Trailing 20% | 20.8% | 31.7% | 7.6% | −28.7% | −28.6% | −5.1% |
| Trailing 25% | 22.4% | 33.7% | 8.7% | −27.7% | −27.7% | −3.6% |
| Hold 40 + stop 15% | 16.5% | 22.6% | 8.9% | −26.4% | −26.4% | −5.2% |
| Hold 40 + trailing 20% | 18.3% | 24.8% | 10.1% | −25.5% | −25.5% | −4.1% |

## What it shows

- **Stops sell the dips S1 profits from.** Insider-bought small caps often fall 10–20% before they recover. A stop locks in the fall and misses the recovery. The tighter the stop, the worse the result. A 25% stop rarely fires, so it ends up the same as no stop.
- **The worst fall isn't caused by single stocks collapsing.** It comes from the whole small-cap market dropping together, as in Sep 2025 to Mar 2026. Stops fire across the book at the bottom, then miss the rebound, so the fall is no smaller.
- **Shorter holds trade return for smoothness.** A 30-session hold cut the worst fall to −22.5%, and it nearly matched the 2024–26 return (10.4% against 10.7%, Sharpe 0.71 against 0.59). But it gave up 14 points a year in 2020–23, when gains took months to build. On the 2020–23 test the 60- and 80-session holds win. Choosing 30 now would mean picking from the fair-test years, which is exactly the overfitting this method avoids.
- **Longer holds (80 sessions)** were best in 2020–23 and slightly better in 2024–26, but they deepen the worst fall to −32%. That isn't worth a change on its own.

## If smoother returns matter more than the highest return

A 30–40 session hold is a fair lower-risk setting: about the same 2024–26 return, a smaller worst fall, and lower returns in boom markets. It is a preference, not an improvement, so production stays at 60. The change is one parameter (`S1Params.hold_days`).
