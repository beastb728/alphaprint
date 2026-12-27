# Insider track records and rare buys: neither improves S1

**Verdict:** S1 stays as it is.
- **Track records:** an insider whose earlier buys did well does not do better on the next one.
- **Rare buys:** an insider's first buy in a year, the first insider buy in a quiet company, and several insiders buying at once don't help reliably either. Inside the stocks S1 trades, every one of these effects flips sign between 2021–23 and 2024–26.

Scripts: `research/insider_track/` (`build.py`, `analyse.py`, `rare.py`).

## Data and method

- **Buys:** 20,593 insider open-market buys from 2020 to 2026, counted once per stock, insider and disclosure day. 15,200 have a full 60-session result.
- **Entry:** the first open after the filing was public.
- **Benchmark:** returns run from open to open and are compared with every NSE stock in the same market-cap band and prior-63-session-return band on the same day.
- **Statistics:** t-statistics in brackets are clustered by entry date.
- **Track record (point in time):** an insider's earlier buys in the same company whose 60-session result was already known on the day of the new buy. The same is built for the insider across all companies, matched by name, and for all insiders of the company. About 6,000 buys had at least 2 known earlier results.
- **Rare-buy features:** these need a year of history, so 2020 buys are left out.
  - Days since this insider's previous buy in the company.
  - Days since any insider's previous buy in the company.
  - How many insiders bought the company in the last 30 days.
- **S1 universe:** rule C, meaning ₹500–2,000 Cr, at least ₹1 Cr a day of trading, and no fall over 30%.

## Track records don't predict the next buy

60-session return against matched peers, S1 universe, same insider and same company:

| Earlier record | 2020–23 | 2024–26 |
|---|---|---|
| No known result yet | +5.7% (3.9) | +2.9% (2.6) |
| Good (mean above +5%) | +1.3% (0.8) | +4.3% (1.9) |
| OK (0 to +5%) | +6.8% (4.0) | −7.4% (−1.5) |
| Poor (0 to −5%) | +4.5% (1.9) | +6.1% (3.1) |
| Bad (below −5%) | +0.5% (0.2) | +6.6% (1.9) |

There is no ordering in either period. Insiders with a good record were among the worst in 2020–23. The insider's record across all companies, and the company's record across all its insiders, show the same lack of pattern (see `analysis.txt` from `analyse.py`).

**Why it probably fails:** insiders who buy repeatedly are mostly promoters creeping up their stake every few weeks. Their results move with their own stock's trend rather than with any skill that carries over. A good insider's next buy is also often in a stock that has already risen.

## Rare buys and clusters don't either

Same measure, buys from 2021 on, S1 universe:

| Feature | 2021–23 | 2024–26 |
|---|---|---|
| This insider's first buy here in a year or more | +2.7% (1.5) | +4.3% (2.7) |
| Repeat within 30 days | +4.7% (4.4) | +2.9% (2.5) |
| Company quiet for a year or more | +3.0% (0.8) | +3.9% (1.6) |
| Company active within 30 days | +3.7% (3.8) | +3.2% (2.9) |
| 1 insider in 30 days | +8.9% (7.1) | +2.5% (2.3) |
| 3 or more insiders in 30 days | −0.4% (−0.2) | +6.1% (2.8) |

**Across all insider buys** (outside S1's filters), first-in-a-year buys (+1.8% and +3.0%) and buys in quiet companies (+2.0% and +3.0%) are mildly better than frequent repeats in both periods. S1's own filters already capture this: inside the S1 universe the gap is gone or reversed.

## What this means

- S1's edge is about *which companies* (size, liquidity, no collapse) and *that an insider bought with their own money*. Who the insider is and how often they buy add nothing that holds up.
- Nothing changes in production, and no backtest variant was run, since no rule passed the event-study stage.
- A crash brake (pausing buys in falling markets) is being tested separately; its report will be in `reports/Crash brake.md`.
