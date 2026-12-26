# Results surprise drift (27 December 2026)

After a quarterly results announcement with a big surprise, do Indian stocks keep drifting the
same way for days or weeks? And is the drift large enough to capture by entering only after the
market's first reaction? This is post-earnings-announcement drift (PEAD). The test runs on
2020–2026 without any reported numbers. The surprise is measured by the **earnings announcement
return (EAR)**: the stock's two-day return around the results, minus that of similar stocks.
In the US, EAR predicts drift on its own and adds to earnings-based surprise measures (Brandt,
Kishore, Santa-Clara and Venkatachalam, 2008).

Scripts: `research/results_drift/` (`panel.py`, `build.py`, `analyse.py`, `rule.py`,
`s1_overlay.py`). Data: the full store `data/research/full.duckdb`.

## Verdict: drift is real but too small to trade long; no S-signal proposed

- **The drift exists in both periods, and its sign never flips.** Sorted by EAR, the top
  decile beats the bottom decile over the next 60 trading days by **+1.9% (t 5.0) in 2020–23**
  and **+1.1% (t 3.4) in 2024–26**, measured against similar stocks and from the entry open,
  after the reaction. In stocks trading at least ₹1 Cr a day, the spread is +3.0% (t 6.5) and
  +1.3% (t 3.6). It roughly halved out of sample.
- **Most of it is on the losing side.** Stocks with a bad reaction keep falling behind similar
  stocks. Stocks with a good reaction drift up only about 1%, which is about what a round trip
  costs.
- **No long rule passes on data it was not fitted to.** The best long rule is L2: EAR ≥ +7%,
  trades ≥ ₹1 Cr a day, abnormal volume ≥ 3×.
  - Against similar stocks over 60 days it earns +2.4% (t 3.4) in 2020–23 and +1.6% (t 2.8) in
    2024–26.
  - After costs that is +1.6% (t 2.2) and +0.9% (t 1.5).
  - Against all stocks after costs it is +0.5% (t 0.7) in 2020–23 and +1.7% (t 2.7) in 2024–26.
  - S1's rule C, measured the same way, earns +3.2% against similar stocks in 2024–26. L2 has
    half S1's edge, adds about 440 trades a year, and its after-cost result is not
    significant in either period.
- **The avoid side is robust, but no current signal can use it.** V2 is liquid stocks with
  EAR ≤ −7%. They lag similar stocks by −3.6% (t −6.4) in 2020–23 and −1.5% (t −3.4) in
  2024–26, and fall behind in all 7 years (only just in 2025).
  - The only signal it could veto is S1, and it would hurt there. Insider buys made after a bad
    reaction still beat similar stocks by +4.2% (2020–23) and +5.2% (2024–26).
  - Insider buying overrides the results reaction, so **do not add it as an S1 veto.**
  - Keep it as a known fact for any future non-insider long signal: avoid stocks for 60
    sessions after an EAR of −7% or worse.

## Method

**Results timing.** Results timing comes from BSE announcements (`bse_ann`, category
`Result`). Follow-up filings are removed by subject: related-party disclosures under Reg 23(9),
newspaper copies, presentations, transcripts, Reg 33(3)(d) declarations, corrections and
non-applicability letters. Board-meeting outcomes whose subject mentions results also count,
because 11% of the time they reach BSE first. A filing more than 30 days after the stock's
previous qualifying filing starts a new release, and the release's time is its earliest filing
(`first_public_at`).

That gives 59,291 releases in stocks traded on NSE, about four a stock a year. 65% are filed
after 15:30 IST.

**Reaction window (point in time).**

- d0 is the first NSE session that can react: the filing day if the results were filed before
  15:30 on a trading day, otherwise the next session.
- EAR is the stock's return from close(d0−1) to close(d0+1), minus the mean of the same window
  for its peer cell.
- Abnormal volume is the mean traded value on d0 and d0+1, divided by the median of the 60
  sessions before d0.

**Entry and returns.**

- Entry is at the open of d0+2, the session after the EAR window closes, so neither the
  reaction nor the next morning's gap counts as profit.
- Returns are measured open to open at +5, +20, +40 and +60 trading days. If the stock has no
  bar on the exit day, the last close is used.
- Prices are chained from close/prev_close, as in `research/outside_stakes/control.py`.

**Yardsticks.** The two yardsticks are the same as in `reports/Outside investor stakes.md`.

- **Similar stocks (peers):** every NSE stock in the same market-cap band (5 bands) and prior
  63-session return band (5 bands), both as known at close(d0−1), held over the same
  entry-to-exit window. Peer returns are winsorised at 1%/99% each day.
- **All stocks, after costs:** the equal-weight mean of every NSE stock's return over the same
  window, minus a round trip of delivery charges plus twice the liquidity slippage on a ₹1 lakh
  order. That cost is 0.8% for liquid stocks and about 2% on average.

**Statistics.** Rules were picked on **2020–23** and checked on **2024–26**. t-statistics are
clustered by entry date. Each event's return is trimmed at 1%/99% of all events.

**Coverage.**

- 42,326 releases have an EAR, an entry and a matched return: 20,814 in 2020–23 and 21,512 in
  2024–26.
- Prices start on 1 January 2020, so the 63-session prior return, and with it the peer cell,
  only exists from April 2020. Results from January–March 2020 are lost.
- Most releases without an EAR are BSE-only companies that were not trading on NSE at the time.

## EAR deciles (deciles formed within each calendar quarter)

Each cell gives the mean against similar stocks, with t in brackets. "Net" deducts each event's
cost.

**2020–23** (20,814 releases)

| Decile | n | mean EAR | 5d | 20d | 40d | 60d | 60d net | vs all stocks 60d net | cost |
|---|---|---|---|---|---|---|---|---|---|
| 1 (worst) | 2,075 | −10.1% | −0.67% (−4.6) | −1.56% (−6.2) | −2.40% (−6.2) | −2.91% (−6.1) | −4.89% | −4.18% (−8.1) | 1.98% |
| 2 | 2,083 | −6.0% | −0.67% (−4.6) | −1.04% (−3.6) | −1.74% (−4.5) | −2.28% (−4.8) | −4.21% | −3.94% (−7.4) | 1.93% |
| 3 | 2,080 | −4.2% | −0.72% (−6.0) | −1.04% (−4.0) | −1.59% (−4.0) | −1.56% (−3.1) | −3.43% | −3.49% (−6.7) | 1.88% |
| 4 | 2,080 | −2.8% | −0.26% (−2.1) | −0.41% (−1.5) | −1.06% (−2.7) | −1.40% (−3.4) | −3.35% | −3.29% (−7.7) | 1.96% |
| 5 | 2,085 | −1.7% | −0.30% (−2.4) | −0.91% (−3.6) | −1.25% (−3.3) | −1.61% (−3.5) | −3.62% | −3.63% (−7.4) | 2.01% |
| 6 | 2,079 | −0.6% | −0.38% (−3.2) | −0.79% (−3.5) | −0.93% (−2.6) | −0.17% (−0.4) | −2.15% | −2.34% (−4.4) | 1.98% |
| 7 | 2,079 | +0.6% | −0.43% (−3.2) | −0.37% (−1.5) | −0.66% (−1.7) | +0.00% (0.0) | −1.87% | −2.52% (−4.6) | 1.87% |
| 8 | 2,082 | +2.3% | −0.31% (−2.3) | −0.23% (−0.8) | −0.61% (−1.6) | +0.33% (0.6) | −1.62% | −2.00% (−3.6) | 1.95% |
| 9 | 2,082 | +5.0% | −0.22% (−1.4) | +0.06% (0.2) | +0.31% (0.7) | +0.77% (1.4) | −1.21% | −1.19% (−2.1) | 1.99% |
| 10 (best) | 2,089 | +12.2% | +0.27% (1.2) | +0.61% (1.6) | +1.21% (2.4) | +0.89% (1.5) | −1.33% | −0.89% (−1.4) | 2.22% |
| **10 − 1** | | | +0.47% (3.3) | +1.08% (4.3) | +1.80% (5.5) | +1.90% (5.0) | | | |

**2024–26** (21,512 releases)

| Decile | n | mean EAR | 5d | 20d | 40d | 60d | 60d net | vs all stocks 60d net | cost |
|---|---|---|---|---|---|---|---|---|---|
| 1 (worst) | 2,146 | −10.2% | −0.43% (−3.2) | −0.74% (−3.3) | −1.07% (−3.2) | −1.22% (−2.8) | −2.57% | −2.24% (−5.0) | 1.35% |
| 2 | 2,152 | −5.8% | −0.38% (−3.0) | −0.54% (−2.5) | −0.94% (−2.9) | −0.90% (−2.3) | −2.34% | −2.11% (−5.3) | 1.46% |
| 3 | 2,151 | −4.0% | −0.59% (−5.2) | −0.82% (−3.8) | −1.53% (−4.6) | −1.38% (−3.4) | −2.95% | −2.93% (−6.9) | 1.60% |
| 4 | 2,154 | −2.7% | −0.25% (−2.3) | +0.02% (0.1) | −0.42% (−1.3) | −0.35% (−0.9) | −1.95% | −2.05% (−4.9) | 1.61% |
| 5 | 2,151 | −1.6% | −0.28% (−2.3) | −0.38% (−1.9) | −0.83% (−2.8) | −1.25% (−3.5) | −2.90% | −2.92% (−7.7) | 1.69% |
| 6 | 2,149 | −0.5% | −0.36% (−3.5) | −0.35% (−1.7) | −0.59% (−2.0) | −0.37% (−1.0) | −2.02% | −2.22% (−5.0) | 1.65% |
| 7 | 2,152 | +0.7% | −0.46% (−3.6) | −0.24% (−1.0) | −0.70% (−2.1) | −0.47% (−1.1) | −2.11% | −2.28% (−5.0) | 1.69% |
| 8 | 2,152 | +2.3% | −0.31% (−2.7) | +0.16% (0.7) | +0.22% (0.6) | +0.32% (0.7) | −1.19% | −1.18% (−2.6) | 1.55% |
| 9 | 2,150 | +4.9% | −0.26% (−1.7) | +0.55% (2.2) | +0.77% (2.0) | +0.69% (1.6) | −0.81% | −0.56% (−1.2) | 1.54% |
| 10 (best) | 2,155 | +12.5% | −0.44% (−2.9) | +0.38% (1.4) | +0.20% (0.5) | +0.92% (1.9) | −0.56% | −0.28% (−0.6) | 1.50% |
| **10 − 1** | | | −0.01% (−0.1) | +0.56% (3.1) | +0.64% (2.6) | +1.07% (3.4) | | | |

How to read this:

- The ordering is close to monotone, and it builds over 20–60 days, as in the US literature.
- Every decile's mean is below its peers, including the middle ones: about −0.8% (2020–23) and
  −0.4% (2024–26) across all releases. Most of this is the 1%/99% trim on the event side, which
  cuts more of the long right tail. The untrimmed mean across all releases is −0.2% and −0.3%.
  Even so, the top decile is only about 1.3–1.7 points above the average release, and cost
  takes most of that.
- In stocks trading at least ₹1 Cr a day, the top decile beats similar stocks by +2.16% (t 3.2)
  and then +1.14% (t 2.1). The bottom decile lags them by −3.81% (t −6.4) and then −1.38%
  (t −2.9).

## By company size and liquidity (EAR quintiles, against similar stocks, 60 days)

| Group | Q5 (best) 2020–23 | Q5 2024–26 | Q1 (worst) 2020–23 | Q1 2024–26 |
|---|---|---|---|---|
| Company < ₹500 Cr | −0.30% (−0.4) | +1.18% (1.5) | −1.86% (−3.1) | −0.33% (−0.5) |
| ₹500–2,000 Cr | +2.21% (2.6) | +0.13% (0.2) | −3.18% (−5.2) | −0.70% (−1.2) |
| ₹2,000–10,000 Cr | +1.41% (1.9) | +1.05% (1.8) | −3.74% (−5.6) | −1.74% (−3.3) |
| ₹10,000–50,000 Cr | +1.21% (1.6) | +0.93% (1.6) | −1.28% (−1.6) | −2.06% (−3.3) |
| > ₹50,000 Cr | −0.89% (−0.8) | +0.56% (0.9) | −3.17% (−2.9) | +0.91% (1.0) |
| Trades < ₹10 L a day | −0.41% (−0.4) | +1.63% (1.4) | +0.08% (0.1) | +1.33% (0.9) |
| ₹10 L–1 Cr a day | +0.88% (1.1) | +0.72% (0.9) | −2.77% (−4.1) | −0.53% (−0.7) |
| ₹1–10 Cr a day | +1.34% (2.1) | +0.66% (1.2) | −3.34% (−6.3) | −1.27% (−2.8) |
| > ₹10 Cr a day | +1.02% (1.8) | +0.77% (1.8) | −2.97% (−4.6) | −1.58% (−3.6) |

- The drift lives in mid caps of ₹2,000–50,000 Cr and in stocks trading at least ₹1 Cr a day.
- In illiquid stocks (under ₹10 L a day) there is none. Those also cost 4.5–5.5% to trade.
- S1's ₹500–2,000 Cr band had the best good-news drift in 2020–23 (+2.2%), but it was gone in
  2024–26 (+0.1%).

**Abnormal volume.** Abnormal volume adds a little on the long side. Top-quintile releases with
volume of 3× or more give +0.87% (t 1.8) and +1.04% (t 2.8). Those with volume under 1.5× give
+0.43% and +0.36%. On the losing side, volume makes no difference.

**Prior return.** Neither side changes much with the prior 63-session return.

## Candidate rules: thresholds fixed on 2020–23, checked on 2024–26

The thresholds of ±7% are the edges of the 2020–23 EAR deciles. "Per year" is releases a year in
that period, with 2020–23 counted as 45 months.

| Rule | Period | Per year | vs similar, 20d | vs similar, 60d | same, after costs | vs all stocks, 60d, after costs | cost |
|---|---|---|---|---|---|---|---|
| All releases (comparison) | 2020–23 | 5,550 | −0.57% (−5.9) | −0.79% (−4.8) | −2.77% (−15.3) | −2.75% (−12.4) | 1.98% |
| | 2024–26 | 7,171 | −0.20% (−2.5) | −0.40% (−2.9) | −1.94% (−12.8) | −1.88% (−10.5) | 1.56% |
| L1: EAR ≥ +7%, trades ≥ ₹1 Cr/day | 2020–23 | 298 | +1.19% (2.9) | +2.18% (3.2) | +1.35% (1.9) | +0.36% (0.5) | 0.84% |
| | 2024–26 | 487 | +0.87% (2.7) | +1.24% (2.3) | +0.49% (0.9) | +1.35% (2.3) | 0.76% |
| **L2: L1 + volume ≥ 3×** | 2020–23 | 245 | +1.33% (3.2) | +2.43% (3.4) | +1.60% (2.2) | +0.52% (0.7) | 0.83% |
| | 2024–26 | 436 | +1.14% (3.4) | +1.63% (2.8) | +0.88% (1.5) | +1.72% (2.7) | 0.75% |
| L3: L1 + company ₹500–10,000 Cr | 2020–23 | 196 | +1.46% (2.9) | +2.35% (2.5) | +1.41% (1.5) | +1.46% (1.5) | 0.94% |
| | 2024–26 | 311 | +1.05% (2.6) | +1.39% (1.9) | +0.51% (0.7) | +1.48% (1.9) | 0.89% |
| V1 (avoid): EAR ≤ −7% | 2020–23 | 593 | −1.54% (−6.2) | −2.75% (−6.1) | −4.70% (−10.4) | −4.06% (−8.3) | 1.96% |
| | 2024–26 | 740 | −0.90% (−4.1) | −1.51% (−3.8) | −2.86% (−7.0) | −2.48% (−5.8) | 1.36% |
| **V2 (avoid): EAR ≤ −7%, trades ≥ ₹1 Cr/day** | 2020–23 | 335 | −2.08% (−7.0) | −3.64% (−6.4) | −4.51% (−7.9) | −4.80% (−7.5) | 0.88% |
| | 2024–26 | 546 | −1.34% (−5.2) | −1.54% (−3.4) | −2.33% (−5.2) | −1.64% (−3.5) | 0.79% |
| V3 (avoid): EAR ≤ −5%, volume ≥ 3× | 2020–23 | 446 | −1.90% (−6.8) | −2.82% (−5.4) | −4.63% (−8.8) | −4.01% (−7.2) | 1.81% |
| | 2024–26 | 600 | −0.75% (−2.9) | −1.08% (−2.4) | −2.36% (−5.3) | −1.75% (−3.8) | 1.29% |

**Year by year, against similar stocks over 60 days** (after costs, against all stocks, in
brackets). Large caps lagged in 2020–21 and caught up in 2024–26. That is why L2's
all-stocks figure is weak in 2020–23 and strong in 2024–26 while its peer figure falls.

| Year | L2 n | L2 | V2 n | V2 |
|---|---|---|---|---|
| 2020 | 146 | +1.36% (−0.63%) | 129 | −2.92% (−3.66%) |
| 2021 | 240 | +3.90% (−0.64%) | 362 | −5.74% (−8.89%) |
| 2022 | 242 | +3.40% (+2.45%) | 372 | −3.53% (−4.57%) |
| 2023 | 291 | +0.95% (+0.43%) | 395 | −2.04% (−1.64%) |
| 2024 | 386 | +2.65% (+1.68%) | 513 | −1.99% (−2.77%) |
| 2025 | 394 | +0.97% (+0.93%) | 456 | −0.30% (−0.67%) |
| 2026 | 529 | +1.29% (+2.52%) | 668 | −2.23% (−1.36%) |

## Would it help S1? (insider buys tagged with the last results reaction)

The test (`s1_overlay.py`) takes every insider open-market buy day that passes S1's rule C: a
₹500–2,000 Cr company, trading at least ₹1 Cr a day, and no fall of more than 30% over 63
sessions. Entry is at the next open. Each buy is tagged with the stock's latest results EAR
that was known before entry, from a release within the previous 63 sessions. Rule C
reproduces closely: +5.5% and +3.2% against similar stocks, compared with +6.1% and +2.9% in
`reports/Which insider buys work.md`.

| Group | Period | n | vs similar, 20d | vs similar, 60d | same, after costs | vs all stocks, 60d, after costs |
|---|---|---|---|---|---|---|
| All rule-C buys | 2020–23 | 1,274 | +1.70% (5.1) | +5.46% (7.6) | +4.35% (6.1) | +5.28% (7.2) |
| last EAR ≤ −5% | | 384 | +0.17% (0.3) | +4.19% (3.4) | +3.06% (2.5) | +3.76% (3.0) |
| last EAR −5%..+5% | | 692 | +1.42% (3.0) | +5.89% (6.4) | +4.77% (5.2) | +5.79% (6.1) |
| last EAR ≥ +5% | | 141 | +7.57% (6.2) | +9.09% (4.1) | +8.00% (3.6) | +9.80% (4.3) |
| All rule-C buys | 2024–26 | 812 | +0.56% (1.4) | +3.21% (4.4) | +2.11% (2.9) | +2.79% (3.5) |
| last EAR ≤ −5% | | 140 | −0.06% (−0.1) | +5.20% (2.9) | +4.12% (2.3) | +4.11% (2.3) |
| last EAR −5%..+5% | | 477 | +0.73% (1.4) | +3.33% (3.5) | +2.24% (2.4) | +3.16% (3.2) |
| last EAR ≥ +5% | | 68 | −1.64% (−1.5) | −4.74% (−2.1) | −5.84% (−2.6) | −5.71% (−2.4) |

- Insiders who buy after a bad results reaction do as well as any other S1 buy. A bad-EAR
  veto would remove good trades.
- Buys after a good reaction were S1's best trades in 2020–23 (+9.1%). In 2024–26 they were
  the worst (−4.7%), on 68 events.
- Neither result is a stable filter, so S1 should ignore the results reaction.
- Many insider buys come right after results, because the trading window reopens 48 hours
  after them.

## How many usable events a year?

About 5,500 releases a year with prices in 2020–23 and 7,200 in 2024–26 (more listings).
Stocks trading at least ₹1 Cr a day account for about 3,200 and 4,900 of them. The rules above
fire 250–550 times a year, so volume is not the problem. Size of edge is.

## Why the edge is small

- Indian results now arrive mostly after the close (65%), and liquid mid and large caps
  reprice within the two-day window.
- What drift remains is slow, about 1–2% over three months. It is concentrated in bad news,
  which a long-only, delivery-based book cannot short.
- The 2020–23 numbers include the 2021 boom year, when bad-news stocks lagged by almost 6%. The
  2024–26 drift is half that.

## Caveats

- Results timing comes from BSE dissemination. If a company filed on NSE a few minutes earlier,
  the BSE stamp is slightly late. That cannot leak the future, because entry is two sessions
  later.
- The cluster rule (30-day gap) occasionally merges a late annual result with the next quarter
  in 2020, when COVID extended the deadlines.
- Market cap before February 2024 is carried forward from half-yearly lists, so cap bands are
  approximate. About 25% of releases have no cap or prior return, mostly BSE-only and newly
  listed stocks.
- 60-day windows overlap within a results season, so t-statistics flatter a little. Releases
  from late 2026 have no 60-day return yet.
- EAR is a price-based surprise. It cannot separate an earnings surprise from other news filed
  on the same day, such as dividends, buybacks or guidance.

## Phase 2: reported numbers (plan only; nothing downloaded)

The condition for phase 2 is only partly met. The drift is real in 2024–26, but the long side
does not clear costs significantly. Reported numbers could sharpen it: in US studies,
standardised unexpected earnings (SUE) and EAR each predict drift separately, and stocks that
are extreme on both drift most. The coordinator decides. The plan below is the cheapest form
that tests the idea.

**What to compute.** From each release:

- Year-on-year growth in sales and in net profit for the quarter.
- SUE: this quarter's profit minus the same quarter last year, divided by the standard
  deviation of that difference over the previous 8 quarters.

Each Ind AS results filing has columns for the current quarter and the same quarter of the
previous year. So one filing per release gives year-on-year growth directly, and SUE needs only
the stock's earlier filings.

**Where.**

- **NSE** publishes each company's results as an XBRL file (on `nsearchives.nseindia.com`),
  listed by its corporate financial-results page and API. The filings engine already uses the
  same pattern for insider trades: one list call, then one XBRL file per filing.
- **BSE** also has an XBRL filings section, and the store already holds every BSE results
  announcement with its exact time. Its attachment is a PDF, though, which is harder to parse
  reliably.
- Prefer NSE XBRL, with the timing taken from the BSE announcement already in the store.
- Endpoint details still need checking before any code is written.

**Terms.** NSE's terms of use ban "systematic or automated data collection"
(`research_notes/India smart money leading signals/access_and_legal.md`). To stay within the
spirit of that:

- Fetch at low volume, one request every 2–3 seconds, from a residential IP.
- Cache every file locally, never re-fetch, and keep the raw data in `data/` (not committed,
  not redistributed).

**Volume.**

- Restrict to stocks trading at least ₹1 Cr a day, where the drift lives: about 1,200–1,300
  companies.
- A holdout-only test (2024–26, 12 quarters) needs about 16,000 XBRL files plus a few hundred
  list calls. At one file every 3 seconds that is about 13 hours, spread over several nights.
- The full 2020–26 history (about 28 quarters, plus 8 earlier quarters for the first SUE
  values) is about 45,000–50,000 files.
- Live use would need about 1,300 files a quarter.
- Recommended order: test 2024–26 first, and backfill only if SUE plus EAR beats L2 by a clear
  margin after costs.

## Possible follow-ups (not done)

- Results as an **exit** signal for S1 positions already held: a bad reaction to results while
  holding.
- A short leg through stock futures, for F&O names only. The bad-news drift (V2) is the robust
  half, but delivery-based paper trading cannot use it.
