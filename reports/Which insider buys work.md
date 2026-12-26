# Which insider buys work (26 December 2026)

Every open-market buy by an insider disclosed on NSE from 2020 to 2026: promoters, directors,
KMP, designated persons and relatives. Buys are grouped into one row per stock per disclosure
day, giving 14,770 buy-days with prices. Entry is at the next open after the disclosure.

There are two yardsticks:

- **Against all stocks:** the equal-weight NSE universe.
- **Against similar stocks:** every NSE stock in the same market-cap band (5 bands) and the same
  63-session prior-return band (5 bands) on the same day.

The second strips out the size and momentum effects that any small or rising stock enjoys.

To avoid fitting noise, patterns were found on **2020–2023** only and then checked on
**2024–2026**. t-statistics are clustered by entry date (shown in brackets). Overlapping 60-day
windows mean they flatter a little.

Scripts: `research/insider_buys/`. Data: the rehearsal store described in
`reports/Backtest rehearsal.md`, plus the market-cap history backfilled today.

## Headline

1. **Insider buying carries information beyond size and momentum.** Against similar stocks,
   insider buys earn about +0.8% at 20 days and +1.5% to +2.1% at 60 days, in both periods.
   Across all buys this does not cover an average round-trip cost of 1.9%.
2. **S1's prior-fall filter picks the wrong half.** Buys after a fall of 5% or more lag similar
   stocks in 2020–23 and only match them in 2024–26. After costs they lose in both periods.
   Buys after a fall of more than 30% lag similar stocks in both periods. This explains most of
   the rehearsal's weak result.
3. **Company size is what matters most, and it held out of sample.** Buys in companies worth
   ₹500–2,000 Cr beat similar stocks by +5.5% over 60 days in 2020–23 and +3.2% in 2024–26.
4. Two strong 2020–23 patterns **did not survive** 2024–26:
   - Big buys relative to company size: +4.7% fell to +0.5%.
   - Buying after a >30% rise: +8.4% fell to +1.1%.
   They belonged to that boom, not to insider buying.

## Candidate rules: found on 2020–23, checked on 2024–26

| Rule | Period | Buy-days / month | vs similar stocks, 60d | same, after costs | vs all stocks, 60d, after costs | cost |
|---|---|---|---|---|---|---|
| All insider buys | 2020–23 | 173 | +2.11% (4.8) | +0.32% (0.7) | −2.45% (−4.1) | 1.86% |
| | 2024–26 | 180 | +1.52% (5.1) | −0.36% (−1.2) | −1.60% (−5.5) | 1.90% |
| Current S1-like (fall ≥5%, ≥₹10 L) | 2020–23 | 31 | −1.71% (−2.2) | −2.99% (−3.9) | −5.77% (−6.4) | 1.28% |
| | 2024–26 | 57 | +0.15% (0.3) | −1.32% (−2.6) | −2.22% (−4.4) | 1.45% |
| A: company ₹500–2,000 Cr | 2020–23 | 46 | +5.53% (7.9) | +4.10% (5.9) | +2.35% (2.1) | 1.50% |
| | 2024–26 | 49 | +3.15% (5.5) | +1.58% (2.8) | +1.61% (2.8) | 1.56% |
| C: A + trades ≥₹1 Cr/day + no fall >30% | 2020–23 | 29 | +6.14% (7.7) | +5.03% (6.3) | +4.90% (5.0) | 1.12% |
| | 2024–26 | 26 | +2.90% (3.5) | +1.80% (2.2) | +2.25% (2.8) | 1.08% |
| D: C + buy ≥₹10 L | 2020–23 | 22 | +6.23% (7.1) | +5.13% (5.9) | +4.86% (4.3) | 1.11% |
| | 2024–26 | 20 | +2.46% (2.8) | +1.37% (1.6) | +0.91% (1.0) | 1.07% |
| E: as C but ₹500–10,000 Cr, ≥₹10 L | 2020–23 | 54 | +3.27% (5.4) | +2.33% (3.9) | +0.05% (0.1) | 0.95% |
| | 2024–26 | 51 | +1.22% (2.6) | +0.27% (0.6) | −0.16% (−0.3) | 0.94% |

**Rule C is the best candidate.** On data it was not fitted to (2024–26) it beats similar stocks
by 2.9% over 60 trading days, and by 2.25% against all stocks after costs. That is about 26
buy-days a month, enough to keep 20 positions filled. Its edge roughly halved from the
discovery period, so expect less live than the 2020–23 numbers suggest. The minimum buy size
(rule D) adds nothing.

## Other findings (against similar stocks, 60 days)

| Group | 2020–23 | 2024–26 | Holds? |
|---|---|---|---|
| Director / KMP only | +4.04% (2.8) | +6.85% (5.1) | yes, though only about 13 a month |
| Designated persons / relatives only | +4.24% (5.6) | +2.72% (4.2) | yes |
| Promoter only | +1.20% (2.4) | +0.65% (1.8) | weak: promoters are 70% of buys but the smallest edge |
| Buy ₹10 L–1 Cr | +2.55% (4.1) | +2.27% (5.0) | yes |
| Buy over ₹10 Cr | +2.76% (3.2) | −1.04% (−1.0) | no |
| Trades ₹1–10 Cr a day | +3.54% (6.4) | +1.42% (3.0) | yes |
| Prior fall >30% | −4.59% (−1.3) | −1.94% (−2.2) | negative in both |
| 3 or more insiders the same day | +2.46% (1.6) | +1.39% (0.9) | no clear edge |
| Promoter already holds 50–70% | −2.73% (−2.8) | +2.96% (1.9) | no |

The edge is mostly a 60-day effect. Against similar stocks, the 5- and 20-day gains are about
+1% and the 60-day gains about 2–5%. S1's 40-day hold is close, and 60 days looks better.

## Caveats

- This is still the rehearsal store: BSE announcements before August 2021 are missing. NSE
  insider data, the input here, is complete.
- Market cap before February 2024 is carried forward from half-yearly lists, so the band edges
  are approximate.
- Prices are chained from `close / prev_close`, which handles splits and bonuses. A few broken
  series are dampened by trimming each day's returns at 1%/99%.
- Costs are the backtester's delivery charges plus liquidity slippage on a ₹1 lakh order. Larger
  orders in ₹1–10 Cr/day stocks will pay more slippage.
- These are event averages, not a portfolio. The backtest with position limits is the real test.

## Suggested changes to S1 (not made yet)

- Drop the prior-fall gate. At most, skip buys after a fall of more than 30%.
- Size band ₹500–2,000 Cr, read from `mkt_market_cap` (today S1 estimates size from insider
  filings), and require at least ₹1 Cr median daily value.
- Hold 60 trading days instead of 40.
- Weight director/KMP buys above promoter buys. Drop the cluster and buy-size bonuses, which
  did not hold out of sample.
- Then rerun the full backtest, keeping 2024–26 as the holdout.
