# Intraday standard rules: none of the four works after costs

**Verdict:** nothing goes to paper trading. Opening range breakout (I1), intraday momentum
(I2), VWAP pullback (I3) and gap fade (I4) all lose money after fees and slippage, in crypto and
in India. In crypto, every rule also loses in every single year from 2020 to 2026.

The reason is simple. Before any cost, each rule makes almost nothing per trade: between −0.05%
and +0.04%. A round trip costs about 0.21% in India and 0.24% in crypto. These rules are public
and easy to code, so other traders already take whatever edge they once had.

**Scripts:** `research/intraday/run_phase1.py`.
- Full tables: `research/intraday/phase1_tables.md`.
- Raw numbers: `phase1_results.json`.
- Every trade: `data/dev/intraday.duckdb`, table `id_trades`, run ids `phase1-*`.
- The rules as approved: `research/intraday/RULES.md`.

## How it was tested

- **Account:** each rule trades alone, on its own ₹1 lakh paper account.
  - Risk per trade: 0.5% of the account.
  - At most ₹25,000 in a position, at most 4 positions open.
  - Trading stops for the day after ₹1,500 of losses.
  - Every position is closed the same day.
- **No peeking:** a rule decides when a bar closes, and the trade fills at the next bar's opening
  price plus slippage. If one bar touches both the stop and the target, the stop is assumed to
  hit first.
- **Costs, India:** Zerodha-style intraday charges (about 0.11% a round trip on ₹25,000) plus
  0.05% slippage on entries and exits, 0.10% on stops.
- **Costs, crypto:** 0.10% a side (Binance) plus 0.02–0.10% slippage; also a second run at
  0.30% a side (Indian exchange with GST).
- **"Raw move per trade"** is the same rule run with no fees and no slippage. It shows whether
  the rule had any edge to begin with.
- **Crypto data:** BTC, ETH, SOL, BNB, XRP and DOGE, 1-minute bars, Jan 2020 – Dec 2026.
  - Trading window: 14:30–21:00 UTC (20:00–02:30 IST).
  - Rules were judged on Jan 2020 – Jun 2025.
  - Jul 2025 – Dec 2026 was held back and run once, at the end.
- **India data:** Nifty 100 and NIFTYBEES. Yahoo's free history turned out shorter than
  expected:
  - 5-minute bars: 2 Nov – 29 Dec 2026, 39 sessions;
  - 1-minute bars: 1 Dec – 29 Dec 2026, 20 sessions.

## Crypto (six years of data)

**Judged period, Jan 2020 – Jun 2025** (base fees)

| Rule | Trades | Wins | Raw move per trade | Net per trade | Net P&L on ₹1 lakh | Profit factor |
|---|---|---|---|---|---|---|
| I1 Opening range breakout | 1,586 | 34% | +0.038% | −0.261% | −₹64,889 | 0.63 |
| I2 Intraday momentum | 4,446 | 22% | +0.008% | −0.276% | −₹95,426 | 0.31 |
| I3 VWAP pullback | 3,545 | 30% | +0.013% | −0.303% | −₹93,111 | 0.33 |

**Held-back period, Jul 2025 – Dec 2026** (run once)

| Rule | Trades | Raw move per trade | Net per trade | Net P&L |
|---|---|---|---|---|
| I1 Opening range breakout | 563 | +0.044% | −0.252% | −₹30,250 |
| I2 Intraday momentum | 1,100 | +0.015% | −0.263% | −₹51,564 |
| I3 VWAP pullback | 874 | +0.005% | −0.312% | −₹49,512 |

**Net P&L by year** (each year starts a fresh ₹1 lakh account)

| Rule | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| I1 | −₹24,774 | −₹6,030 | −₹5,504 | −₹29,690 | −₹19,923 | −₹20,285 | −₹18,164 |
| I2 | −₹42,134 | −₹50,606 | −₹44,213 | −₹30,875 | −₹44,616 | −₹44,169 | −₹34,997 |
| I3 | −₹35,799 | −₹45,580 | −₹42,205 | −₹27,479 | −₹37,781 | −₹37,436 | −₹38,906 |

- **At Indian-exchange fees (0.30% a side)** all three wipe out almost the whole ₹1 lakh.
- **Tax makes it worse still.** Over the whole period, the winning trades would have owed
  ₹13,000–38,000 of tax (30% of each win), even though every rule lost overall. India's crypto
  tax gives no relief for losing trades.
- Gap fade (I4) is India only: crypto trades around the clock and has no opening gaps.

## India (39 sessions, so a first look)

| Rule | Bars | Trades | Wins | Raw move per trade | Net per trade | Net P&L |
|---|---|---|---|---|---|---|
| I1 Opening range breakout | 5-minute | 150 | 39% | +0.021% | −0.186% | −₹6,393 |
| I1 Opening range breakout | 1-minute | 64 | 41% | −0.046% | −0.261% | −₹3,724 |
| I2 Intraday momentum, NIFTYBEES | 5-minute | 22 | 9% | +0.013% | −0.195% | −₹1,059 |
| I2 Intraday momentum, Nifty 100 stocks | 5-minute | 156 | 23% | −0.046% | −0.261% | −₹9,314 |
| I3 VWAP pullback | 5-minute | 601 | 29% | −0.000% | −0.234% | −₹28,401 |
| I3 VWAP pullback | 1-minute | 342 | 25% | −0.013% | −0.265% | −₹19,056 |
| I4 Gap fade | 5-minute | 73 | 45% | +0.034% | −0.179% | −₹2,953 |

Thirty-nine sessions is a short, single stretch of market mood, so India's numbers alone could
be bad luck. They tell the same story as six years of crypto, though: the raw move per trade is
about zero, and costs decide the result. Before costs, none of the rules comes within a tenth of
what it would need.

## What it shows

- **The cost hurdle is the whole story.** Each rule needs a raw edge of more than 0.2% a trade
  just to break even. None reaches even 0.05%.
- **More trades means bigger losses.** Momentum and VWAP pullback trade the most and lose the
  most.
- **These are not near misses.** Halving fees would still leave every rule losing, and so would
  limit orders. They are not worth tuning either: nudging thresholds on data like this is how
  backtests start to fit noise.
- **What a working rule must look like:** few trades, each with an expected move of 1% or more,
  set off by information most traders don't use. Phase 2 is built that way:
  - liquidation snap-back;
  - funding-settlement drift;
  - filing shock;
  - Korea premium spikes;
  - expiry-day pin;
  - circuit-limit magnet;
  - exchange listing announcements.

## What is running now

- **A nightly timer, `alphaprint-intraday.timer`,** runs daily at 20:00 IST, kept apart from
  S1's 21:30 run. It:
  - archives the day's 1-minute bars for 537 NSE stocks: the Nifty 100, NIFTYBEES, and every
    stock with ≥ ₹20 crore median daily traded value;
  - adds the past week's crypto bars;
  - replays the paper account. With no approved rules the account sits at ₹1,00,000.
- **The India archive** grows by one session a night. In about six months, rules that need long
  India history can be tested properly. That includes a rerun of these four, as a cross-check.
