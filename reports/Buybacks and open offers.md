# Buybacks and open offers (27 December 2026)

Do Indian buyback announcements or takeover open offers predict excess returns over the
following days to weeks, for someone who buys at the next open after the news is public?
The test uses every BSE announcement from 2020 to 2026 that mentions a buyback of equity or an
open offer. Prices are NSE's, so targets listed only on BSE drop out.

Scripts: `research/buybacks/` (`build.py`, `control.py`, `analyse.py`, `rule.py`).
Data: the full store `data/research/full.duckdb`.

## Verdict: no edge

**Neither buybacks nor open offers give a long signal that survives costs out of sample, so
no S-signal is proposed.**

- **The market prices buyback news before the next open.** The first buyback news of an
  episode (usually the board-meeting notice "to consider a buyback") gaps the stock up about
  **+3.7% against similar stocks before the next open**: +3.8% (t 10.9) in 2020–23 and +3.6%
  (t 8.4) in 2024–26. Only about 1% more comes in the following 1–5 sessions, which is less
  than costs in stocks trading ₹1 Cr a day, and none of it repeated in 2024–26.
- **After that, buyback stocks lag.** Over 60 sessions, first-news stocks trail similar stocks
  by **−7.4% (t −5.1) in 2020–23 and −2.7% (t −1.4) in 2024–26**. The lag is concentrated after
  the board approval and the record date of tender offers, when the arbitrage demand leaves.
- **Drift between the board notice and the approval is real but small:** +1.8% (t 3.6) in
  2020–23 and +1.1% (t 1.7) in 2024–26 over a median of 3 sessions. In stocks trading ₹1 Cr
  a day it falls to +1.2% and +0.3%, which is below costs in the holdout.
- **The tender-offer gap is not capturable on price alone.** Holding from the next open to the
  ex-date earns about nothing against similar stocks. The ex-date itself costs −2.2% against
  similar stocks (t −9 to −11). Whether tendering pays depends on the acceptance ratio, which
  is not in the data. On 35 tenders with a known price, the break-even acceptance ratio is
  18% (2020–23) and 44% (2024–26). Retail priority is capped at ₹2 lakh of holding, so this
  could never carry more than a small position in the engine.
- **Open offers do not drift reliably.** In stocks trading ₹1 Cr a day, the 60-day result
  against similar stocks is −4.5% (t −1.4) in 2020–23 and +6.3% (t 1.8) in 2024–26. The
  striking small-cap result (+20% in both periods) is not tradable: 19 of its 31 entry days
  were locked at the upper price band.

If anything is worth keeping, it is the negative 60-day drift after buyback news, as a
possible **veto**: do not open new longs within 60 sessions of a company's buyback
announcement. It points the same way in both periods but is weak in the holdout (t −1.7 in
liquid stocks), and very few S1 trades will overlap with buybacks. Low priority.

## Data and method

**Buybacks.** 7,151 BSE announcements mention a buyback; 53 about debentures, bonds or
commercial paper are dropped. Each announcement gets a stage from its subject and headline
(BSE gives no body text and PDFs are not parsed here):

| Stage | Announcements | Examples |
|---|---|---|
| Board-meeting notice | 286 | "meeting … is scheduled on …, to consider a proposal for buyback" |
| Board approval | 584 | board meeting outcome, "board approves buyback", board resolution |
| Public announcement | 428 | PA under Buyback Regulations, newspaper copies |
| Draft / letter of offer | 99 / 319 | tender offers only |
| Record date | 214 | tender offers only |
| Offer opening | 62 | |
| Closure / extinguishment | 1,105 | post-buyback PA, extinguishment of shares |
| Daily report | 3,704 | open-market buybacks only (Regulation 18) |
| Other | 354 | shareholder resolutions, corrigenda, deferrals |

Announcements of one stock less than 150 days apart form an **episode**: 343 buyback episodes.
An episode counts as a **tender** if it has a record date or letter of offer or says "tender"
(229). It counts as **open market** if it has daily reports or says "open market" or "stock
exchange mechanism" (66). The remaining 48 are unclear. In 254 episodes a board notice came first, and in 64 the first
news was the approval itself. The record date is NSE's buyback ex-date from `corporate_actions`
(148 of NSE's 209 buyback ex-dates matched an episode). Where none matched, it is the date
parsed from the record-date announcement. The **buyback price** is the first "price of Rs X"
or "Rs X per share" in any announcement of the episode: 64 episodes. It usually comes from a
later announcement repeating the price fixed at approval, which approximates point-in-time
knowledge.

**Open offers.** BSE subcategories "Open Offer", "Open Offer - Updates" and "Public
Announcement-Open Offer", plus subjects that say "open offer". Announcements less than 180
days apart form one episode, and the first is the public announcement (PA): 712 episodes.
The regulation is read from the text: control change (Reg 4, often with 3(1)) 427, substantial
acquisition (Reg 3(1) only) 31, creeping 10, voluntary 6, delisting 3, unknown 235. Only 142
PAs have NSE prices; most open-offer targets are small BSE-only companies.

**Events.** These are first buyback news, board notice (when it came before the approval),
approval after a notice, record-date announcement, closure, open-offer PA, offer opening and
post-offer. Each has a public timestamp (`first_public_at`). Entry is at the next NSE open
(news after 15:30 IST enters the following day), via the `event_study` engine run one year at
a time. 1,341 events have prices.

**Yardsticks**, as in `reports/Outside investor stakes.md`:

- **Against similar stocks:** every NSE stock in the same market-cap band (5) × prior
  63-session return band (5) on the entry day, winsorised 1%/99% within the cell.
- **Against all stocks, after costs:** the engine's equal-weight universe, minus delivery
  charges plus slippage on a ₹1 lakh order.

**Windows**, all measured against similar stocks:

- **Gap:** from the last close before the news to the entry open. This is the part the
  next-open buyer cannot get.
- **Run-up:** the 20 sessions before the news.
- **Notice to approval:** from the entry open after the notice to the last close before the
  approval was public.
- **To the ex-date:** for tenders, from the entry open to the ex-date open, and to 20 sessions
  after the ex-date.

Patterns were looked for on **2020–23** only and checked on **2024–26**. t-statistics are
clustered by entry date (in brackets). Returns are trimmed at the 1%/99% of all events.

## Candidate rules: picked on 2020–23, checked on 2024–26

"Gap" is what happened before the entry open (not earned). "Net" deducts the round-trip cost.
For rules B and C, the all-stocks column is the raw return minus cost.

| Rule | Period | n | Per year | Hold | Gap (missed) | vs similar | same, net | vs all stocks, net | cost |
|---|---|---|---|---|---|---|---|---|---|
| Buyback first news, all | 2020–23 | 167 | 42 | 60d | +3.83% (10.9) | −7.42% (−5.1) | −8.55% (−5.8) | −10.69% (−7.9) | 1.16% |
| | 2024–26 | 116 | 39 | 60d | +3.60% (8.4) | −2.71% (−1.4) | −3.84% (−1.9) | −4.52% (−2.3) | 1.20% |
| Buyback first news, ≥ ₹1 Cr/day | 2020–23 | 139 | 35 | 60d | +3.23% (10.1) | −5.89% (−3.8) | −6.72% (−4.3) | −10.00% (−6.7) | 0.81% |
| | 2024–26 | 91 | 30 | 60d | +3.17% (7.2) | −3.53% (−1.7) | −4.29% (−2.0) | −5.06% (−2.4) | 0.76% |
| Same, 5-day hold | 2020–23 | 139 | 35 | 5d | | +1.01% (1.9) | +0.19% (0.4) | +0.49% (0.9) | 0.81% |
| | 2024–26 | 91 | 30 | 5d | | +0.17% (0.2) | −0.60% (−0.7) | −0.60% (−0.7) | 0.76% |
| A: board notice, ≥ ₹1 Cr/day, 5d | 2020–23 | 111 | 28 | 5d | +3.96% (13.2) | +1.40% (2.2) | +0.57% (0.9) | +0.92% (1.4) | 0.82% |
| | 2024–26 | 61 | 20 | 5d | +4.19% (8.8) | +0.55% (0.5) | −0.24% (−0.2) | −0.32% (−0.3) | 0.79% |
| B: board notice, ≥ ₹1 Cr/day, exit before approval | 2020–23 | 111 | 28 | ~3d | +3.96% (13.2) | +1.24% (2.8) | +0.43% (1.0) | +0.54% (0.9) | 0.82% |
| | 2024–26 | 61 | 20 | ~3d | +4.19% (8.8) | +0.33% (0.6) | −0.45% (−0.8) | −0.39% (−0.7) | 0.79% |
| C: board notice, all, exit before approval | 2020–23 | 131 | 33 | ~3d | +4.70% (13.3) | +1.83% (3.6) | +0.73% (1.5) | +1.23% (1.8) | 1.17% |
| | 2024–26 | 80 | 27 | ~3d | +4.91% (11.1) | +1.07% (1.7) | −0.16% (−0.3) | −0.14% (−0.2) | 1.28% |
| Open offer PA, all | 2020–23 | 66 | 16 | 60d | +2.62% (3.2) | +0.16% (0.0) | −1.56% (−0.5) | −2.74% (−0.8) | 2.04% |
| | 2024–26 | 76 | 25 | 60d | +2.49% (4.3) | +7.97% (2.5) | +6.51% (2.1) | +5.24% (1.6) | 1.41% |
| Open offer PA, ≥ ₹1 Cr/day | 2020–23 | 43 | 11 | 60d | +1.65% (1.9) | −4.51% (−1.4) | −5.37% (−1.7) | −8.32% (−2.7) | 0.87% |
| | 2024–26 | 55 | 18 | 60d | +1.31% (2.5) | +6.32% (1.8) | +5.62% (1.6) | +5.14% (1.4) | 0.68% |
| D: open offer PA, control (Reg 4), 5d | 2020–23 | 36 | 9 | 5d | +4.06% (3.4) | +5.45% (2.2) | +3.49% (1.4) | +2.60% (1.2) | 2.15% |
| | 2024–26 | 27 | 9 | 5d | +3.00% (2.4) | +4.22% (1.7) | +2.52% (1.1) | +1.49% (0.6) | 1.71% |
| E: open offer PA, company < ₹500 Cr, 60d | 2020–23 | 13 | 3 | 60d | +6.28% (3.9) | +21.06% (2.2) | +16.59% (1.7) | +23.29% (3.1) | 4.61% |
| | 2024–26 | 18 | 6 | 60d | +7.53% (4.8) | +20.00% (2.7) | +16.60% (2.2) | +14.97% (1.9) | 3.40% |
| E′: E, entry day not band-locked | 2020–23 | 3 | 1 | 60d | | | | | |
| | 2024–26 | 9 | 3 | 60d | +7.98% (3.4) | +11.54% (1.3) | +8.75% (1.0) | +5.84% (0.6) | 2.79% |

- **Rules A to C** carry a real 2020–23 effect before costs, but after costs none clears t 1.5
  in either period, and all are negative after costs in 2024–26.
- **Rule D** is positive in both periods before costs. After about 2% costs it is +3.5% (t 1.4)
  and +2.5% (t 1.1) on 9 events a year. That is too weak and too thin to use.
- **Rule E** looks like the best result in the study, and it is an artefact:
  - 19 of its 31 entry days traded at a single price (high = low), locked at the upper band.
    A next-open buy order would not have filled.
  - Its returns sit at the trim caps, which means runs of consecutive upper circuits.
  - Most of these stocks trade under ₹50 lakh a day.
  - Only 12 entries were tradable, and that is too few to judge (E′).

## The questions, answered

### How much of the move happens before the next open, and does any remain?

Almost all of it happens before the next open. Results against similar stocks:

| Event | Period | Run-up 20d | Gap to entry open | +1d | +5d | +20d | +60d |
|---|---|---|---|---|---|---|---|
| Buyback first news | 2020–23 | +0.40% (0.5) | +3.83% (10.9) | +0.56% (1.7) | +0.60% (1.1) | −1.78% (−1.9) | −7.42% (−5.1) |
| | 2024–26 | +1.47% (1.7) | +3.60% (8.4) | +0.88% (2.2) | +1.34% (1.6) | −1.08% (−1.1) | −2.71% (−1.4) |
| Board notice (first news) | 2020–23 | −1.08% (−1.2) | +4.70% (13.3) | +0.86% (2.3) | +1.09% (1.7) | −1.56% (−1.4) | −7.76% (−4.5) |
| | 2024–26 | +0.26% (0.2) | +4.91% (11.1) | +1.34% (2.8) | +2.19% (2.0) | −0.09% (−0.1) | +0.12% (0.0) |
| Approval after a notice | 2020–23 | +4.69% (5.3) | +0.85% (1.9) | −0.61% (−1.8) | −1.66% (−2.8) | −4.35% (−5.1) | −10.10% (−6.2) |
| | 2024–26 | +5.42% (4.5) | +1.60% (2.5) | −0.04% (−0.2) | −0.64% (−1.4) | −2.11% (−2.1) | −3.19% (−1.3) |
| Record-date announcement | 2020–23 | +4.55% (4.2) | +1.33% (2.8) | −0.71% (−1.8) | −1.87% (−3.2) | −7.14% (−7.7) | −13.26% (−5.6) |
| | 2024–26 | +4.27% (4.4) | +2.10% (3.5) | +0.45% (1.4) | −0.20% (−0.4) | −3.12% (−3.2) | −3.16% (−1.4) |
| Closure / extinguishment | 2020–23 | +0.54% (0.7) | +0.57% (2.1) | −0.18% (−0.8) | −0.57% (−1.3) | −1.73% (−1.6) | −2.59% (−1.4) |
| | 2024–26 | −2.46% (−2.3) | −0.12% (−0.5) | −0.02% (−0.1) | −0.84% (−1.8) | −0.41% (−0.4) | −2.62% (−1.2) |

- There is no sign of leakage before the first news: the 20-day run-up is flat.
- The notice is the information event. The approval adds little, because the market already
  expects it.
- What remains after the entry open is about +1% over 1–5 sessions. In stocks trading ₹1 Cr a
  day that is +1.0% (t 1.9) and then +0.2% (t 0.2) at 5 days, against costs of about 0.8%.
- The stocks then give back more than the gap.
- **The bigger the gap, the worse the next 60 days:**
  - First news gapping more than 8% against similar stocks: −18.9% (t −5.6) in 2020–23 and
    −7.4% (t −1.7) in 2024–26 over 60 days.
  - First news that did not gap up: −0.7% and −12.6%. Inconsistent.
- **Tender against open market (first news, 60 days against similar stocks):**
  - Tender: −8.3% (t −4.8), n 99, in 2020–23 and −2.0% (t −0.9), n 86, in 2024–26.
  - Open market: −2.6% (t −0.9), n 44, and +1.8% (t 0.3), n 15.
  - Both gap about +3–4%. Open-market buybacks lag less, as expected: there is no tender
    arbitrage to unwind.
- **When the approval is the first news** (no separate notice) the gap is only +0.7% and +0.1%,
  and 60 days later the stock has lagged by −6.2% and −9.9%. These are mostly companies that
  announce the buyback alongside results, and the price may already reflect it.

### Is there drift after the board-meeting notice, before the approval?

Yes, before costs. From the entry open after the notice to the last close before the approval
was public, a median of 3 sessions:

| | 2020–23 | 2024–26 |
|---|---|---|
| All notices | +1.83% (3.6), n 131 | +1.07% (1.7), n 80 |
| Trades ≥ ₹1 Cr a day | +1.24% (2.8), n 111 | +0.33% (0.6), n 61 |
| Trades < ₹1 Cr a day | +5.67% (2.8), n 20 | +3.71% (2.0), n 19 |

The illiquid group drifts most, but it costs about 2.9% to trade and has about 6 events a
year. The liquid group's drift is below its 0.8% cost in the holdout. This is rules B and C
above: no edge after costs.

### Do tender buybacks with a high premium leave a capturable gap?

**On price alone, no.** From the entry open after the first news to the ex-date, in tender
offers, against similar stocks:

| | 2020–23 | 2024–26 |
|---|---|---|
| Entry open to ex-date open | −1.07% (−1.0), n 82 | +1.04% (1.0), n 76 |
| same, raw | +1.93% (1.7) | +2.77% (2.7) |
| The ex-date gap itself | −2.20% (−8.9) | −2.30% (−11.2) |
| Entry open to ex-date + 20 sessions | −5.02% (−3.6) | −3.37% (−2.5) |
| Median sessions, entry to ex-date | 14.5 | 11 |

- Entering at the approval instead of the first news is worse: −4.6% (t −4.7) to the ex-date
  in 2020–23 and −0.2% in 2024–26.
- **Premium.** Only 64 episodes give a price in the headline, so premium cuts have 2–15 events
  each. Median premium over the last close before the news is 26%. There is no monotone pattern
  from a premium of 10–20% through 20–30% to 30% or more, in either period.
- **Acceptance ratio.** The test buys at the entry open, tenders everything, has a fraction *a*
  accepted at the buyback price, and sells the rest 20 sessions after the ex-date. This uses the
  35 tender offers with a known price. It is price only: it ignores the 2–3 weeks the accepted
  shares are tied up and the ₹2 lakh small-shareholder cap.

| | 2020–23 (n 25) | 2024–26 (n 10) |
|---|---|---|
| Median premium over pre-news close / over entry price | 27% / 25% | 19% / 15% |
| Unaccepted shares, entry to ex + 20 (raw) | −0.46% (−0.2) | +0.42% (0.1) |
| Net, a = 10% | +1.53% (0.5) | +0.58% (0.1) |
| Net, a = 25% | +6.20% (2.1) | +2.67% (0.7) |
| Net, a = 50% | +13.99% (4.2) | +6.14% (2.1) |
| Break-even acceptance ratio (median) | 18% | 44% |

Whether this pays depends on actual retail acceptance ratios, which are in the post-buyback
announcements' PDFs and were not parsed. Even if it pays, it is limited to a ₹2 lakh holding
per buyback, about 40 tenders a year. It needs a tender instruction through the broker, which a
paper-trading engine does not model. It is not a signal for the engine as built. It could be a
manual side trade if the acceptance ratios check out (see follow-ups).

### Do open offers drift?

Not reliably. Against similar stocks:

| Open-offer PA | 2020–23 | 2024–26 |
|---|---|---|
| Run-up 20 sessions before | +8.36% (4.1) | +6.64% (5.1) |
| Gap to entry open | +2.62% (3.2) | +2.49% (4.3) |
| +5 sessions | +3.85% (2.1) | +2.95% (2.3) |
| +60 sessions | +0.16% (0.0) | +7.97% (2.5) |
| +60, trades ≥ ₹1 Cr a day | −4.51% (−1.4), n 43 | +6.32% (1.8), n 55 |
| +60, control change (Reg 4) | +1.12% (0.3), n 36 | +13.03% (2.1), n 27 |
| +60, company ₹2–10k Cr | −15.39% (−5.8), n 14 | +3.06% (0.7), n 28 |

- The run-up of 7–8% in the 20 sessions before the PA is the clearest pattern. The deal
  (share purchase agreement or preferential allotment) leaks or is announced by the target
  first.
- After the PA, the 5-day move of about +3–4% is mostly small, illiquid targets moving in
  upper circuits.
- The 60-day result changes sign between periods.
- Later stages show nothing: offer opening is −1.8% (t −0.5) and post-offer −0.4% (t −0.1) at
  60 days in 2024–26.

### How many events a year are there in stocks trading at least ₹1 Cr a day?

| Year | Buyback first news (all) | ≥ ₹1 Cr/day | of which tender / open market / unclear (all) | Open-offer PA (with NSE prices) | ≥ ₹1 Cr/day |
|---|---|---|---|---|---|
| 2020 | 50 | 37 | 29 / 11 / 10 | 18 | 7 |
| 2021 | 31 | 28 | 19 / 8 / 4 | 18 | 11 |
| 2022 | 53 | 45 | 29 / 21 / 3 | 17 | 14 |
| 2023 | 33 | 29 | 22 / 4 / 7 | 13 | 11 |
| 2024 | 39 | 36 | 36 / 0 / 3 | 25 | 18 |
| 2025 | 18 | 12 | 15 / 0 / 3 | 29 | 21 |
| 2026 | 59 | 43 | 35 / 15 / 9 | 22 | 16 |

That is about 30–35 liquid buyback announcements and about 15 liquid open offers a year.
No open-market buybacks were found in 2024–25. 2026 shows 15 again (daily Regulation 18
reports), so the type split by year should be read loosely.

## Why it probably does not work

- A buyback is public news with a known price and a fixed schedule. Arbitrageurs and retail
  tenderers bid the stock up on the notice, before the next open.
- The price then reverts as the offer passes. The record date and ex-date are where the
  tender premium leaves the share price.
- In India, the 15% retail reservation makes the tender itself the trade. Nothing about the
  company's future is signalled beyond what the gap already prices. The −3% to −7% 60-day lag
  says buybacks, if anything, mark local tops.
- Open offers are similar. The trigger (a share purchase agreement or allotment) is usually
  disclosed before or with the PA, and most targets are illiquid shells.

## Caveats

- **Capture is by keyword on subject and headline.** 61 of NSE's 209 buyback ex-dates did not
  match an episode, mostly where the announcements never say "buyback" in the subject or
  headline. Some approvals are filed as generic "Outcome of Board Meeting" and are missed, so a
  few "first news" dates may be the PA rather than the board notice.
- **Buyback prices** come from headlines for 64 episodes. Approval PDFs carry them for nearly
  all, so the premium cuts are thin.
- **Open offers:** only 142 of 712 PAs have NSE prices. The regulation is unknown for a third.
  The first announcement of an episode is taken as the PA, which for a few episodes is a later
  stage when the PA was filed under another subcategory.
- **Episodes** are cut at gaps of 150 days (buybacks) and 180 days (open offers). Two buybacks
  in one stock within 5 months merge.
- **Similar-stock returns use the close/prev_close chain**, so a buyback ex-date shows as a real
  price move. That is correct for a holder who does not tender. A tendering holder's gain is the
  acceptance arithmetic above.
- **Entry-day band locks** affect 25 of 142 open-offer PAs and 4 of 283 buyback first-news
  events. Except for rule E′, they are not removed from the tables.
- 60-session windows overlap, so t-statistics flatter a little. Events after about late September 2026
  have no 60-day return yet. Market cap before February 2024 is carried forward from half-yearly
  lists.

## Possible follow-ups (not done)

- **Buyback veto for S1:** skip new longs within 60 sessions of buyback first news. Test it on
  S1's own trades: overlap will be small, and the holdout t is only −1.7.
- **Tender acceptance ratios:** parse the post-buyback public announcement PDFs for the retail acceptance ratio, then redo the tender arithmetic with actual ratios.
  This would settle whether a manual ₹2 lakh tender trade pays. It needs the attachments, which
  the filings pipeline could fetch.
- **Open-offer run-up:** the 7–8% move in the 20 sessions before the PA suggests looking at the
  target's own earlier announcements (share purchase agreement, preferential allotment to an
  acquirer). This overlaps S2 and is unlikely to beat it.
