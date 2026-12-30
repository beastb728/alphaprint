# Intraday crypto event rules: liquidation snap-back and funding drift both fail

**Verdict:** nothing goes to paper trading. Neither rule makes money after fees:
- **I5, liquidation snap-back:** buy after a forced-selling crash, sell after a forced-buying spike;
- **I6, funding-settlement drift:** trade the half hour before the 16:00 UTC funding payment.

Both fail every part of the pass bar. Two extra checks also fail:
- running I5 all day instead of only in the evening window;
- running I6 with the final funding rate, which a real trader cannot know in advance.

The second check matters because it rules out a bug in I6. Even with perfect knowledge of the rate, the drift is not there.

**What we learned:**
- **I5 had a real edge in the raw price moves**, about +0.10% a trade before costs, more than double the best standard rule in Phase 1. It is still smaller than the ≈0.30% a round trip costs.
- **I5 has almost stopped firing.**
  - 2020–2021: 399 trades, and that is where nearly all the losses are.
  - 2022–2026: only 59 trades, roughly break-even.
  - The crypto market has become deeper, so violent 5-minute cascades on these six coins are now rare.
  - Even if I5 worked, it would trade only a few times a year: too few to judge, and too few to matter.
- **I6 has no edge at all**: +0.02% a trade before costs in the judged period and −0.01% in the held-back period. It wins only 26% of trades because the 0.5% stop gets hit by ordinary noise.

**Scripts and outputs:**
- The script: `research/intraday/run_phase2.py`.
- Full tables: `research/intraday/phase2_tables.md`.
- Raw numbers: `research/intraday/phase2_results.json`.
- Every trade: `data/dev/intraday.duckdb`, table `id_trades`, run ids `phase2-*`.

## How it was tested

The account, costs and the no-peeking rules are the same as in Phase 1 (see `reports/Intraday standard rules.md`): ₹1 lakh, 0.5% risk per trade, 0.10% fee a side plus slippage, and everything closed by 21:00 UTC.

New in Phase 2:
- **Futures data**, from Binance's public archive:
  - funding rates: every 8-hour payment since 2019–2020 for all six coins, about 7,000 each;
  - open interest: every 5 minutes since Sep 2020, about 534,000–665,000 snapshots per coin.
- **I5, liquidation snap-back:**
  - **Trigger:** price falls (or rises) at least 2% for BTC/ETH, or 3.5% for the others, within 5 minutes.
  - **Confirmation:**
    - the biggest 1-minute volume in that move is at least 5× the 24-hour average;
    - open interest drops at least 3%, a sign that positions were force-closed. This check is skipped before Sep 2020, when there is no open-interest data.
  - **Entry:** on the first bar that turns back.
  - **Stop:** just beyond the extreme.
  - **Target:** half of the move recovered, or exit after 60 minutes.
- **I6, funding drift:**
  - **Which way:** compares the latest known funding rate with its own past 90 days.
    - When the rate is in the top 5% (longs paying a lot), go short at 15:30 UTC.
    - When it is in the bottom 5%, go long.
  - **Exit:** 16:05 UTC, just after the payment, with a 0.5% stop.
  - **Funding:** the actual 16:00 payment is counted as a cost or a credit.

## Results

**Judged period, Jan 2020 – Jun 2025** (base fees)

| Rule | Trades | Wins | Raw move per trade | Net per trade | Net P&L on ₹1 lakh | Profit factor | Worst drop |
|---|---|---|---|---|---|---|---|
| I5 Liquidation snap-back | 455 | 55% | +0.100% | −0.196% | −₹19,250 | 0.67 | ₹20,436 |
| I6 Funding-settlement drift | 1,753 | 26% | +0.021% | −0.277% | −₹70,485 | 0.38 | ₹70,805 |
| I5 all day (side check) | 914 | 50% | +0.072% | −0.228% | −₹43,742 | 0.63 | ₹43,980 |
| I6 with final rate (side check) | 1,733 | 25% | +0.017% | −0.282% | −₹70,730 | 0.40 | ₹71,092 |

The pass bar needs a profit factor of at least 1.2 and a worst drop under ₹10,000. No rule comes close.

**Held-back period, Jul 2025 – Dec 2026** (run once)

| Rule | Trades | Raw move per trade | Net P&L |
|---|---|---|---|
| I5 Liquidation snap-back | 3 | +0.189% | −₹136 |
| I6 Funding-settlement drift | 409 | −0.013% | −₹27,551 |

**I5 by year** (trades / net P&L)

| 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|
| 154 / −₹5,710 | 245 / −₹14,113 | 25 / +₹1,197 | 22 / −₹426 | 9 / −₹198 | 2 / +₹202 | 1 / −₹338 |

I6 loses in every year, between −₹7,000 and −₹34,000 a year.

**At Indian-exchange fees (0.30% a side)**, both rules lose far more:
- I5: −₹47,154;
- I6: −₹97,554.

India's 30% tax on winning crypto trades would make every result worse still.

## What this means

Six intraday crypto ideas have now been tested: four standard rules and two event rules. All of them lose money after costs. A clear pattern has emerged:
- **Small, frequent moves are eaten by fees.** A rule that trades hundreds of times a year needs more than 0.3% a trade just to break even. None of the public ideas gets near that.
- **The one idea with a raw edge (I5) depends on rare panics**, and those have mostly disappeared since 2021.

This does not prove that no crypto algorithm can work. It does show that intraday crypto rules on these six large coins, at retail costs, are a poor place to look. Better places to look:
- slower rules with fewer, larger moves (days, not minutes);
- event types where the move is much larger than 0.3%, such as new exchange listings (idea N6 in `research/intraday/RULES.md`).

## Note for later

If a funding-rate rule ever does pass, live paper trading would need another free source of funding data. Binance's archive is monthly, and its live API is blocked on this connection.
