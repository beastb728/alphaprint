# Outside investor stakes (27 December 2026)

Does it pay to follow an outside investor who builds a stake of 5% or more in an Indian stock?
The test uses every SAST Regulation 29 acquisition disclosed on NSE from 2020 to 2026. An
outside investor is any acquirer not flagged as a promoter. Regulation 29(1) is filed when an
acquirer reaches 5%, and 29(2) when a holder of 5% or more changes by 2%.

Filings are grouped into one row per stock per disclosure day, and the largest stake change that
day describes the event. That leaves 2,664 outside-investor events with prices. 8,685 promoter
acquisitions are kept for comparison, and 449 trustee, lender and pledge events are set aside.
Entry is at the next open after the filing became public.

There are two yardsticks, as in `reports/Which insider buys work.md`:

- **Against similar stocks:** every NSE stock in the same market-cap band and prior 63-session
  return band on the same entry day.
- **Against all stocks, after costs:** the equal-weight NSE universe, minus a round-trip cost of
  delivery charges plus slippage on a ₹1 lakh order.

Patterns were looked for on **2020–2023** only and then checked on **2024–2026**. t-statistics
are clustered by entry date (in brackets). Each event's return is trimmed at the 1%/99% of all
events, because a few broken price chains (schemes, relistings) show moves of +1,000% or more.

Scripts: `research/outside_stakes/` (`build.py`, `control.py`, `analyse.py`, `rule.py`).
Data: the full store `data/research/full.duckdb`.

## Verdict: no edge

**Outside investors building a stake do not predict excess returns, so no S-signal is proposed.**

- Across all outside investors, the result against similar stocks over 60 days was **−0.9%
  (t −1.1) in 2020–23** and **+1.0% (t 1.8) in 2024–26**. After costs, the result against all
  stocks was negative in both periods: −3.7% and −1.1%.
- There is no reaction around the filing either. The 1-day and 5-day returns against similar
  stocks are within ±0.2% in both periods, so the market treats these filings as non-news.
- No cut found in 2020–23 held up in 2024–26 after costs (table below). The best 2020–23 rule
  (D: after a 10%+ fall, single acquirer) earned +4.7% (t 2.1). In 2024–26 it earned +0.5%
  (t 0.5), which is −2.1% after costs against all stocks. This is the same decay seen with the
  boom-era patterns in the insider-buys study.
- Promoter acquisitions, the comparison group, are slightly positive before costs (+1.6% and
  +0.5% at 60 days) and lose after costs. These include creeping acquisitions, inter-se
  transfers and allotments; their open-market buys are already covered better by S1.

## Candidate rules: picked on 2020–23, checked on 2024–26

Events counted once per stock per day. "Per year" is events a year in that period.

| Rule | Period | Per year | vs similar, 20d | vs similar, 60d | same, after costs | vs all stocks, 60d, after costs | cost |
|---|---|---|---|---|---|---|---|
| Promoter acquisitions (comparison) | 2020–23 | 1,085 | +0.06% (0.2) | +1.61% (3.2) | −0.55% (−1.1) | −1.78% (−3.2) | 2.25% |
| | 2024–26 | 1,448 | +0.55% (3.0) | +0.51% (1.5) | −1.46% (−4.2) | −2.81% (−7.6) | 1.99% |
| All outside investors | 2020–23 | 281 | −0.01% (0.0) | −0.89% (−1.1) | −2.34% (−2.9) | −3.73% (−4.8) | 1.55% |
| | 2024–26 | 514 | +0.14% (0.5) | +1.02% (1.8) | −0.28% (−0.5) | −1.11% (−1.9) | 1.43% |
| Outside, crossed 5%, market buy | 2020–23 | 90 | −0.18% (−0.3) | −0.39% (−0.3) | −1.67% (−1.3) | −5.23% (−4.2) | 1.36% |
| | 2024–26 | 140 | −0.04% (−0.1) | +0.16% (0.2) | −1.01% (−0.9) | −1.89% (−1.7) | 1.28% |
| A: known investor | 2020–23 | 16 | −0.17% (−0.1) | +4.56% (1.2) | +2.73% (0.7) | +1.55% (0.4) | 1.84% |
| | 2024–26 | 16 | −1.77% (−1.2) | −0.46% (−0.2) | −1.73% (−0.6) | −2.86% (−1.0) | 1.34% |
| B: outside, after a 10%+ fall | 2020–23 | 43 | +1.61% (1.4) | +3.82% (1.7) | +2.28% (1.1) | −1.50% (−0.7) | 1.60% |
| | 2024–26 | 137 | +0.80% (1.4) | +1.33% (1.3) | −0.05% (−0.1) | −1.28% (−1.2) | 1.41% |
| C: B + trades ≥ ₹1 Cr/day | 2020–23 | 30 | −0.92% (−1.1) | +0.13% (0.1) | −0.60% (−0.3) | −5.80% (−3.1) | 0.73% |
| | 2024–26 | 99 | +0.57% (0.9) | +0.95% (0.9) | +0.22% (0.2) | +0.06% (0.1) | 0.72% |
| D: B + single acquirer | 2020–23 | 40 | +1.85% (1.6) | +4.69% (2.1) | +3.16% (1.4) | −0.70% (−0.3) | 1.59% |
| | 2024–26 | 127 | +0.57% (1.0) | +0.49% (0.5) | −0.86% (−0.8) | −2.06% (−1.8) | 1.37% |
| E: known investor or corporate, market buy | 2020–23 | 39 | +0.29% (0.2) | −1.18% (−0.5) | −3.15% (−1.4) | −1.53% (−0.7) | 2.00% |
| | 2024–26 | 44 | −1.04% (−1.0) | −0.80% (−0.4) | −2.43% (−1.3) | −4.20% (−2.2) | 1.82% |

Rule B's gain is mostly what any stock does after a fall. Once it is limited to stocks that
trade at least ₹1 Cr a day (rule C), the 2020–23 edge goes away.

## The questions, answered (outside investors, against similar stocks, 60 days)

**Does crossing 5% or adding to a stake matter?** No. Neither is reliably positive.

| | 2020–23 | 2024–26 |
|---|---|---|
| Crossed 5% | −0.35% (−0.3), n 648 | +0.23% (0.3), n 824 |
| Added, already ≥ 5% | −1.58% (−1.4), n 475 | +1.92% (2.1), n 717 |

**Does it matter who the acquirer is?** Not in any way that repeats. Acquirers were classified
from the filed name: trustees and lenders first, then a list of about 50 well-known Indian
investors and their vehicles, then insurers, mutual funds, banks and NBFCs, foreign funds,
corporates, and individuals.

| Acquirer | 2020–23 | 2024–26 |
|---|---|---|
| Mutual fund | −1.04% (−0.9), n 325 | −0.46% (−0.6), n 553 |
| Foreign fund | −2.71% (−1.7), n 218 | +1.46% (1.0), n 303 |
| Insurer (mostly LIC) | +0.52% (0.2), n 102 | −1.79% (−1.1), n 76 |
| Corporate | +0.18% (0.1), n 191 | +1.63% (1.0), n 235 |
| Individual | −0.99% (−0.4), n 164 | +4.71% (2.8), n 278 |
| Known investor (Kacholia, Kedia, Goel, Damani, Kela …) | +4.56% (1.2), n 66 | −0.46% (−0.2), n 49 |
| Bank / NBFC | −2.52% (−0.6), n 45 | −4.09% (−1.1), n 39 |

Individuals in 2024–26 are the only group with t above 2. They were negative in 2020–23, their
median is about zero, and they cost 2.5% to trade (illiquid small caps).

**Does the size of the stake matter?** No consistent pattern by resulting stake (5–7.5%,
7.5–10%, 10–15%, 15–25%) or by size of change. A resulting stake of 15–25% is +1.0% (0.2) in
2020–23 and +6.8% (2.0) in 2024–26, on fewer than 90 events in each period.

**Does market vs off-market matter?** Not really. Open-market buys gave −1.04% (−1.1) and
+1.40% (1.8). Preferential allotments gave −3.24% (−1.1) and +4.45% (2.0), and allotments
overlap S2, which is already weak. There are too few true off-market or block deals (8 and 0)
to judge. About 30% of filings say only "Others".

**Does company size matter?** Unlike for insider buys, no. Companies of ₹500–2,000 Cr gave
−0.38% and −1.41%. Companies under ₹500 Cr gave +1.18% and +4.00% before costs, but cost 3.3–3.6%
to trade and their medians are negative.

**Exclusions.**

- Promoters, debenture trustees, lenders and pledge invocations (Catalyst, Vistra, SBICAP Trustee
  and others) were excluded from the outside group. The trustee/pledge events are flat in both
  periods (−0.02%, +1.10%), so they neither help nor hurt.
- Acquirers ending at 25% or more are in takeover or open-offer territory: +0.3% in 2020–23 and
  −6.9% (−2.6) in 2024–26, on 34 and 62 events. That is too few and too inconsistent to use as a
  veto.
- Mergers and schemes are rare (30 events).
- Filing lag makes no difference: 0–2 days does no better than more than 10 days.

**How many usable events a year?** 281 a year in 2020–23 and 514 a year in 2024–26 for all
outside investors. In stocks trading at least ₹1 Cr a day, that is about 190 and 370 a year. Volume
would be enough, but none of the subsets has an edge.

## Why it probably does not work

Most Regulation 29 acquirers are institutions crossing 5% in liquid mid and large caps:
mutual funds, LIC and foreign funds. Their buying is visible earlier in bulk and block deals
and in quarterly shareholding patterns, and filings arrive a median of 5 days after the trade.
By disclosure there is nothing new to learn. The information-rich buyers (well-known
individuals) are too few, about 16 events a year, and their 2020–23 edge did not repeat.

## Caveats

- Acquirer class comes from name matching, so a few names are mislabelled. For example,
  Mitsubishi UFJ shows up as an individual and a few Indian firms as foreign funds. The known-
  investor list is hand-made and not exhaustive.
- `is_promoter` is the filer's own flag. A few group companies tagged non-promoter (for example
  Bengal & Assam Company at a 50% stake) are counted as outside investors.
- Market cap before February 2024 is carried forward from half-yearly lists, so the band edges
  are approximate. 97% of events have a market cap.
- Same costs as the insider study: delivery charges plus liquidity slippage on ₹1 lakh.
- 60-day windows overlap, so t-statistics flatter a little. Events from late 2026 have no
  60-day return yet.

## Possible follow-ups (not done)

- Outside investors **selling below 5%** (4,505 non-promoter Reg 29(2) disposals) as a veto
  for S1, in the same way insider selling was tested.
- Known-investor buys from bulk deals plus SAST together, which would give more events than
  SAST alone, as a test of whether "famous investor" names carry anything.
