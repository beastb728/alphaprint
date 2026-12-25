# Warning signals on 2020–2026 NSE data (S3, S4, S9)

First test of the India veto signals on real data, run 2026-12-26 while the filings backfill
finishes. Buy signals (S1, S2) and the other vetoes (S5, S6) need the filings data and are not
tested here.

**Method.** For each signal, only its first warning was counted (S3's 5-day renewals were
dropped), so every row is one fresh event. A hypothetical buy is placed at the next market open
after the event became public, and returns are measured +1, +5, +20 and +60 trading days later.
The abnormal return (AR) is that return minus the equal-weight return of all NSE stocks over the
same window. Delisted stocks are included. t-statistics are clustered by entry date, plus a
stricter version clustered by month.

A good veto shows a **negative** AR: buying those stocks would have done worse than the market.

## Results

| Signal | Events | +1 day | +5 days | +20 days | +60 days | t at +20 (date / month) |
|---|---|---|---|---|---|---|
| S3 surveillance, all lists | 16,252 | −0.61% | −1.57% | **−2.26%** | −1.86% | −10.6 / −6.3 |
| S3 short-term ASM | 9,633 | −0.75% | −1.66% | −2.05% | −1.80% | −7.8 / −4.3 |
| S3 long-term ASM | 6,184 | −0.37% | −1.29% | −2.09% | −1.34% | −5.9 / −5.1 |
| S3 GSM | 435 | −1.01% | −3.63% | **−9.36%** | **−10.74%** | −9.5 / −11.6 |
| S4 anchor 30-day unlock | 641 | **−0.56%** | −0.47% | +0.47% | +0.36% | +0.6 / +0.5 |
| S9 bulk buy, don't chase | 12,258 | +0.28% | +0.39% | **+1.32%** | +1.97% | +5.1 / +3.3 |

Mean abnormal returns. At +1 day, S4's t is −3.1 (date) and −2.4 (month).

## What it means

- **S3 works and should stay.** Stocks put under surveillance keep underperforming for about a
  month. Only about a third beat the market over 5–20 days. GSM is by far the strongest
  warning: about −9% against the market over 20 days, with very high confidence. The 20/60/120
  day maximum veto lengths look right. The effect fades by 60 days for ASM, but not for GSM.
- **S4 works, but only for a day or two.** The dip around the anchor unlock is about −0.6% at
  +1 day and gone by +5. That matches the research. A veto from 1 day before to 4 days after the
  unlock is already about right; there's no case for making it longer.
- **S9 points the wrong way on average.** After a bulk buy, the average stock *beats* the market
  (+1.3% at 20 days, +2.0% at 60). So blocking those stocks would, on average, block winners.
  But the median stock still lags (−2.8% at 20 days) and fewer than half beat the market: a few
  big winners pull the average up. Before trading costs a bulk buy is a weak buy sign, but after
  costs it loses money (−1.3% at 20 days), because these are mostly small, illiquid stocks.
  **Recommendation:** turn S9 off as a veto for now. Revisit it in Phase 2 as a filtered buy
  signal: by buyer type (known funds against individuals), deal size against market cap, and
  liquidity.

## Caveats

- These are event averages, not portfolio results. The real test is the full backtest with the
  S1/S2 entries, once the filings data is in.
- Most flagged stocks are small and illiquid. Round-trip costs and slippage on them run about
  2.5–3.5%. A veto doesn't pay those costs; it avoids them.
- The comparison is with the equal-weight market, which small stocks dominate. Medians are
  strongly negative at 60 days for every group, partly because returns on small stocks are skewed.
- Point-in-time stamps for surveillance and deals are partly estimated (circular publication
  time, or trade date 21:00).

Reproduce: `alphaprint signals run --codes S3,S4,S9 --run-id warn1` on a copy of the market
store, export each signal's first warnings to CSV, then
`alphaprint backtest event-study --csv <file>`.
