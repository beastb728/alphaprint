# First full India backtest

Run on 26 Dec 2026, using all signals that are on by default (S1–S6) and the complete 2020–2026 filings history. The data is a snapshot taken while the last ~28,000 BSE attachments were still being parsed. Those mainly affect S2 (preferential allotments), so S2's numbers will change a little once that finishes.

Setup:
- ₹10 lakh starting capital, up to 20 positions, at most 10% in any one stock.
- Each entry fills at the next open after the signal is public.
- Results are after Indian delivery charges, liquidity slippage and capital-gains tax.
- Signals run `full1`; the store is a merge of the dev-store snapshots.

![Equity curve](First%20full%20backtest.png)

## Headline

| | 2020–26 | 2020–23 | **2024–26** | Max drawdown |
|---|---|---|---|---|
| Strategy (after costs and tax) | **23.0%/yr** | 33.2%/yr | **10.7%/yr** | −27.8% |
| Nifty 50 | 11.0%/yr | — | ~5.2%/yr | −38.4% |
| Equal-weight all stocks (no costs, no tax) | 25.6%/yr | — | ~5.5%/yr | −42.9% |

- Sharpe ratio: 0.85.
- ₹10 lakh grew to ₹42.4 lakh.
- 497 trades in 275 stocks: 385 independent events (separate entry days).
- 57% of trades made money, with an average trade of +8.0% held for about 48 trading days.
- Costs took 2.8% a year and tax 3.4% a year. Before both, the strategy made 29.2% a year.

These numbers match the S1 stress test with the sell veto (22.7% / 32.6% / 10.6%). That run already had the full insider history, so the extra filings changed little here.

## How to read it

- **The 2024–26 period is the fair test**, because S1's rules were chosen using 2020–23 data. Over 2024–26 the strategy made about 10.7% a year, against roughly 5% for both Nifty and the equal-weight market. That is about 5 points a year better, after costs and tax.
- **Over 2020–26 as a whole, it did not beat an equal-weight basket of all stocks.** That basket made 25.6% a year before costs and tax, because 2020–23 was a huge small-cap rally. Against that basket the strategy's alpha is +3.5% a year with a beta of 0.78, so part of its return comes simply from holding small stocks.
- **The bad stretch:** a −27.8% drawdown from Sep 2025 to Mar 2026. 2025 as a whole was −2%, versus −8% for the equal-weight market.

## Calendar years

| Year | Strategy | Equal-weight | Nifty |
|---|---|---|---|
| 2020 | 39.4% | 44.0% | 14.8% |
| 2021 | 71.9% | 82.5% | 24.1% |
| 2022 | 7.6% | 8.6% | 4.3% |
| 2023 | 21.6% | 46.4% | 20.0% |
| 2024 | 23.8% | 29.1% | 8.8% |
| 2025 | −2.0% | −8.1% | 10.5% |
| 2026 | 11.4% | −1.1% | −3.2% |

## Per signal

| Signal | Trades | Hit rate | Mean | Median | P&L (% of capital) | Avg hold (trading days) |
|---|---|---|---|---|---|---|
| S1 insider buys | 454 | 57.9% | +8.5% | +4.9% | +402% | 52 |
| S2 preferential allotments | 43 | 48.8% | +2.5% | −0.2% | +10.5% | 14 |

- **S1 does almost all of the work.**
- **S2 is weak:** its median trade loses money. It has only 43 trades, and its data is still incomplete (attachments are being parsed), so it should be re-checked when that finishes before deciding anything. It is the obvious candidate for the same "which ones work" study S1 got.
- **The vetoes:**
  - S3–S6 blocked 87 entries and forced 95 exits.
  - S5 (rating downgrades) triggered 6 exits.
  - Their individual effect isn't measured here.

## Not done yet

- Re-run once the attachment queue finishes (mainly affects S2).
- Measure each veto's effect (on vs off).
- Start paper trading.
