# S1 stress test (26 December 2026)

Does the rebuilt S1 (insider buys in ₹500–2,000 Cr companies trading at least ₹1 Cr a day; see
`reports/Which insider buys work.md`) hold up when its settings move, when costs double, and
against a placebo? All runs use the rehearsal store, with BSE announcements only from August
2021. NSE insider data, which S1 uses, is complete. Each run: ₹10 lakh, after costs and tax, the
same S2 entries and S3–S6 vetoes.

**2024–26 is the fair test.** The settings were chosen on 2020–23 data. Over 2024–26 the Nifty
returned about 5.2% a year and the equal-weight universe about 5.5% a year, both before costs
and tax.

Method: S1 was run once with loose settings (`research/s1_stress/wide.json`), and each variant
was cut from that run using the size, liquidity and prior return written in each signal's
reason (`variants.py`). Each variant was then backtested (`bt.py`). Cutting from one run keeps
746 of the real run's 791 entries; the rest differ through rounding in the reason text and the
30-day rearm. So variants are compared with their own baseline, "baseline (rebuilt)".

## Results

CAGR after costs and tax.

| Variant | 2020–26 | 2020–23 | **2024–26** | Max drawdown | S1 trades |
|---|---|---|---|---|---|
| Real S1 run (no sell veto) | 22.7% | 33.7% | **9.4%** | −31.6% | 502 |
| **Real S1 run with the insider-sell veto** | **22.7%** | 32.6% | **10.6%** | **−27.8%** | 475 |
| Baseline (rebuilt) | 23.5% | 36.3% | **8.2%** | −30.6% | 489 |
| *Size band* | | | | | |
| ₹200–1,000 Cr | 16.0% | 25.5% | 4.5% | −16.3% | 264 |
| ₹300–2,000 Cr | 22.6% | 35.2% | 7.5% | −31.3% | 501 |
| ₹750–1,500 Cr | 18.1% | 27.4% | 6.7% | −23.0% | 320 |
| ₹1,000–2,000 Cr | 14.9% | 20.8% | 7.5% | −25.5% | 323 |
| ₹500–3,000 Cr | 31.7% | 50.1% | 10.5% | −26.2% | 548 |
| ₹300–3,000 Cr | 30.1% | 46.8% | 10.7% | −26.8% | 572 |
| ₹500–5,000 Cr | 28.0% | 47.3% | 6.0% | −30.2% | 568 |
| ₹2,000–10,000 Cr | 19.1% | 35.5% | **0.3%** | −34.4% | 526 |
| Any size (₹100–20,000 Cr) | 25.4% | 47.0% | **1.3%** | −30.6% | 631 |
| *Liquidity floor* | | | | | |
| ₹50 L a day | 27.3% | 44.6% | 7.5% | −28.2% | 550 |
| ₹2 Cr a day | 15.6% | 21.7% | 8.0% | −20.3% | 331 |
| *Prior-fall filter* | | | | | |
| None | 26.2% | 40.0% | 9.9% | −31.8% | 500 |
| Skip falls over 20% | 22.5% | 35.6% | 7.0% | −32.3% | 462 |
| *Hold* | | | | | |
| 40 days | 20.3% | 26.6% | 12.2% | −28.6% | 554 |
| 80 days | 28.5% | 44.1% | 10.2% | −35.4% | 428 |
| *Portfolio and costs* | | | | | |
| 10 positions | 25.4% | 45.3% | 2.9% | −30.7% | 288 |
| 30 positions | 18.4% | 27.3% | 7.5% | −21.3% | 534 |
| Costs and slippage ×2 | 19.3% | 32.0% | 4.2% | −34.8% | 489 |
| ***Placebo*** (random stocks passing S1's filters, no insider buy in 90 days, same days) | | | | | |
| Placebo draw 1 | 7.1% | 18.3% | **−6.3%** | −45.8% | 478 |
| Placebo draw 2 | 7.8% | 22.5% | **−9.0%** | −43.5% | 465 |
| Placebo draw 3 | 12.0% | 26.9% | **−5.2%** | −46.0% | 522 |

## What it shows

1. **The edge comes from the insider buying, not from the stock type.** On the same days,
   random stocks of the same size, liquidity and prior return made 7–12% a year and *lost*
   5–9% a year in 2024–26. S1 made 23% and +8–11%. That gap, about 15 points a year, is the
   strongest evidence so far that the signal is real.
2. **No cliff edges.** Across sensible settings for size band, liquidity, prior fall and hold,
   2024–26 stays between +4.5% and +12% a year. The exact ₹500–2,000 Cr band is not a lucky
   pick. Widening the top to ₹3,000 Cr did as well or better in both periods.
3. **The edge is in smaller companies.** Above ₹2,000 Cr it vanishes in 2024–26 (0.3%), and
   with no size limit it is diluted to 1.3%.
4. **Costs matter.** Doubling costs and slippage cuts 2024–26 from 8.2% to 4.2% a year. Keeping
   execution cheap (liquid stocks, limit orders near the open) is part of the strategy.
5. **Don't concentrate.** Ten positions looked great in 2020–23 (45%) and nearly flat in 2024–26
   (2.9%). Twenty to thirty is steadier.
6. **The insider-sell veto helps a little.** 2024–26 rose from 9.4% to 10.6% a year and max
   drawdown fell from −31.6% to −27.8%, with total return the same.

## Caveats

- 2020–23 numbers are in-sample, and every strategy and placebo did well in that boom. Judge by
  2024–26.
- 2024–26 is only three years, with one bad year (2025). +8–11% a year over about 5% for the
  index is a modest edge, not a money machine. Paper trading has to confirm it.
- This is still the rehearsal store. The full run after the filings backfill will refresh S2 and
  the announcement-based vetoes.

## Possible next tweaks (not made)

- Raise the size cap to ₹3,000 Cr. It was as good or better in both periods and gives more
  trades. The study chose ₹2,000 Cr on 2020–23 only, so changing it now means peeking at
  2024–26. Paper trading would be the clean test.
- A 40-day hold had the best 2024–26 result (12.2%) but a worse 2020–23. Keep 60 for now.
