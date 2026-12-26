# Insider selling as an exit signal (26 December 2026)

Can insider sells on NSE tell S1 when to get out, or which entries to skip? This study covers
every insider sell disclosed on NSE from 2020 to 2026. It uses the same method as
`reports/Which insider buys work.md`:

- one row per stock per IST disclosure day
- entry at the next open
- returns against the equal-weight universe and against similar stocks: the same market-cap
  band and the same prior-63-session-return band, on the same day
- t-statistics clustered by entry date (shown in brackets)
- patterns found on **2020–23**, then checked on **2024–26**

Scripts: `research/insider_sells/`. Data: the rehearsal store (`data/research/rehearsal.duckdb`).
No signal code was changed.

## Answer

1. **Insider sells do predict underperformance, but it is small.** Across all 15,983 sell-days,
   stocks trail similar stocks by −1.9% over 60 days in 2020–23 and −1.6% in 2024–26. The 5- and
   20-day effects mostly vanish in 2024–26. On its own, a sell is not tradeable.
2. **As an exit signal for S1: ignore it.** A sell during an S1 hold does not reliably predict a
   worse rest-of-hold. A weak pattern in 2020–23 disappears in 2024–26.
3. **As a veto on new S1 entries: use it.** S1 entries where a promoter or promoter-group member
   sold in the prior 30 days, or where any insider sold on the buy's own disclosure day, trail
   the other S1 entries by **9–11% over 60 days**. That holds in 2020–23 and in 2024–26. It
   costs 5–11% of entries.
4. **ESOP sells:** leave them out of the veto. There are too few in S1 names to judge. Across the
   whole market they carry about the same small negative signal as other sells.
5. **Sell size:** there is no size below which sells are just noise. Small sells (under ₹10 lakh)
   are as negative as larger ones across the market. The veto needs no minimum size.

## Recommended rule

Skip an S1 entry if either is true. Count only open-market sells that are not ESOP-related, and
only those disclosed by the time of the buy.

- **V1:** a promoter or promoter-group member of the same company sold in the 30 calendar days
  up to and including the buy's disclosure day, or
- **V2:** any insider (any category) sold on the same disclosure day as the buy.

Use no minimum sell size. Do not add an exit rule.

## 1. All insider sells (Question 1)

Sample: 15,983 sell-days with an open-market sell that is not ESOP-related and no insider buy
the same day. 23,392 sell-days of every kind had prices.

**Against similar stocks, % (t):**

| Group | n 2020–23 | 5d | 20d | 60d | n 2024–26 | 5d | 20d | 60d |
|---|---|---|---|---|---|---|---|---|
| All sell-days | 10,359 | −0.38 (−5.8) | −0.89 (−6.0) | −1.89 (−7.5) | 5,624 | −0.10 (−1.0) | −0.25 (−1.5) | −1.55 (−5.3) |
| Promoter / group sold | 2,666 | −0.71 (−3.9) | −1.50 (−4.1) | −2.80 (−4.5) | 2,153 | −0.22 (−1.2) | −0.01 (−0.0) | −0.67 (−1.2) |
| Director sold (no promoter) | 772 | −0.95 (−3.6) | −1.48 (−2.5) | −3.62 (−3.9) | 349 | −0.30 (−0.9) | −1.42 (−2.3) | −5.15 (−4.9) |
| KMP only | 383 | +0.03 (+0.1) | −0.48 (−1.0) | −0.72 (−0.7) | 165 | −1.26 (−2.9) | −1.14 (−1.3) | −6.26 (−4.0) |
| Designated person | 4,003 | −0.28 (−3.3) | −0.84 (−4.3) | −1.65 (−4.8) | 1,262 | −0.05 (−0.4) | −0.26 (−1.0) | −0.36 (−0.7) |
| Other / relative | 2,535 | −0.09 (−0.8) | −0.25 (−1.0) | −0.98 (−2.4) | 1,695 | +0.17 (+1.2) | −0.24 (−0.8) | −2.42 (−4.9) |
| Sold < ₹10 L | 1,369 | −0.52 (−2.9) | −1.88 (−5.4) | −2.57 (−4.6) | 905 | −0.08 (−0.3) | −0.38 (−0.9) | −3.05 (−4.1) |
| ₹10 L–1 Cr | 5,684 | −0.27 (−3.4) | −0.55 (−2.9) | −1.74 (−5.5) | 2,605 | −0.05 (−0.3) | −0.20 (−0.8) | −1.12 (−2.5) |
| ₹1–10 Cr | 2,584 | −0.43 (−3.1) | −1.05 (−3.7) | −1.95 (−4.0) | 1,537 | −0.12 (−0.8) | −0.42 (−1.4) | −1.94 (−3.7) |
| > ₹10 Cr | 722 | −0.79 (−2.9) | −1.16 (−2.3) | −1.55 (−1.4) | 577 | −0.31 (−1.2) | +0.16 (+0.3) | −0.04 (−0.0) |
| > 0.2% of company | 1,154 | −1.43 (−4.7) | −2.90 (−4.3) | −7.05 (−7.1) | 1,116 | −0.24 (−0.8) | −0.60 (−1.3) | −1.03 (−1.2) |
| Stake down > 0.25 pp | 1,082 | −1.37 (−4.2) | −2.77 (−3.8) | −6.97 (−6.6) | 1,048 | −0.30 (−1.0) | −0.70 (−1.4) | −1.03 (−1.1) |
| Sold 50–99% of own holding | 1,016 | −0.27 (−1.2) | −1.06 (−2.3) | −2.21 (−3.0) | 469 | −0.19 (−0.7) | −0.53 (−1.1) | −1.35 (−1.3) |
| Sold entire holding | 1,497 | −0.53 (−3.0) | −0.74 (−2.1) | −1.08 (−1.6) | 720 | +0.36 (+1.5) | −0.50 (−1.2) | −2.26 (−3.4) |
| 3+ sellers the same day | 1,115 | −0.77 (−3.7) | −1.65 (−4.4) | −2.84 (−3.5) | 608 | −0.17 (−0.8) | −0.49 (−1.2) | −3.21 (−4.4) |
| After a fall of 10–30% | 931 | −0.60 (−3.3) | −2.22 (−4.1) | −5.84 (−7.8) | 769 | −0.88 (−3.5) | −1.47 (−3.3) | −3.98 (−5.4) |
| After a fall > 30% | 293 | −2.31 (−3.5) | −8.44 (−6.9) | −13.64 (−6.7) | 234 | −1.75 (−2.2) | −5.24 (−4.8) | −10.45 (−6.5) |
| After a rise of 10–30% | 2,854 | −0.24 (−2.2) | −0.36 (−1.5) | −0.41 (−1.0) | 1,452 | +0.23 (+1.6) | +0.64 (+2.1) | +0.04 (+0.1) |
| After a rise > 60% | 738 | −0.75 (−2.0) | −0.94 (−1.3) | −1.57 (−1.2) | 269 | −0.52 (−0.9) | −1.70 (−1.8) | −2.28 (−1.2) |
| Company < ₹500 Cr | 1,358 | −1.24 (−4.1) | −2.71 (−3.9) | −6.86 (−7.5) | 1,117 | −0.19 (−0.6) | −0.94 (−1.8) | −3.60 (−4.6) |
| ₹500–2,000 Cr | 1,246 | −0.21 (−1.0) | −0.88 (−2.5) | −2.12 (−3.1) | 854 | −0.37 (−1.5) | −0.23 (−0.5) | −3.23 (−4.0) |
| ₹2,000–10,000 Cr | 2,431 | −0.33 (−2.5) | −0.84 (−3.0) | −0.61 (−1.1) | 1,075 | +0.17 (+0.9) | +0.01 (+0.0) | +0.17 (+0.3) |
| > ₹50,000 Cr | 2,428 | −0.26 (−3.6) | −0.45 (−3.0) | −1.75 (−6.5) | 1,213 | −0.14 (−1.4) | −0.26 (−1.2) | −0.62 (−1.6) |

How to read it:

- **The effect is a slow 60-day drift.** The 5- and 20-day effects mostly vanish in 2024–26.
- **Sells after a fall are the clearest:** −10% to −14% at 60 days for sells after a fall of more
  than 30%, in both periods. S1 already blocks buys after a fall of more than 30%.
- **Sells after a rise mean little.** Insiders taking profits after a rally do not predict much.
- **Big sells relative to company size** (over 0.2% of the company, or a stake cut by more than
  0.25 pp) were strong in 2020–23 but faded in 2024–26. This repeats the buy study, where big
  buys relative to company size also faded.
- **Director sells** held up in both periods (−3.6%, −5.2%). There are few of them.
- Against the equal-weight universe the numbers look much worse: −6.2% (2020–23) and −2.8%
  (2024–26) at 60 days. That is mostly because sellers are large companies, which lagged during
  the small-cap boom. The similar-stocks yardstick removes that.

## 2. Sells while S1 holds the stock (Question 2, the main one)

S1 positions were rebuilt from the events using the current rule:

- an open-market insider buy in a company worth ₹500–2,000 Cr
- median daily value of at least ₹1 Cr
- 63-session return of at least −30%
- at most one entry per stock per 30 days
- 60-session hold

That gives 767 positions with a full window: 464 in 2020–23 and 303 in 2024–26. They beat similar
stocks by +5.7% (t 4.5) and +2.8% (t 2.2) over 60 days, close to the buy study's rule C. The
pledge veto is left out.

130 positions (17%) saw an insider sell that was not ESOP-related during the hold. For each one,
"rest" is the return from the next open after the sell to the planned exit. "vs still held"
compares that with every position that had no sell by the same day of the hold, measured from
that same day. That is the decision S1 would face: exit now or keep holding.

| Sell during the hold | Period | n | Rest vs similar stocks | Rest vs still-held positions | Next 20d vs similar stocks |
|---|---|---|---|---|---|
| First sell | 2020–23 | 56 | −1.67 (−0.7) | −4.03 (−1.6) | +0.05 (0.0) |
| | 2024–26 | 32 | +1.85 (+0.7) | −0.20 (−0.1) | +1.91 (+1.0) |
| Every sell-day | 2020–23 | 158 | +0.43 (+0.2) | −1.86 (−1.1) | +1.44 (+1.2) |
| | 2024–26 | 73 | +2.46 (+1.5) | +0.68 (+0.4) | +3.68 (+2.6) |
| First sell by promoter / group | 2020–23 | 21 | −6.58 (−2.3) | −9.07 (−3.1) | −3.75 (−2.2) |
| | 2024–26 | 18 | −0.68 (−0.3) | −2.73 (−1.0) | +0.07 (0.0) |
| First sell over ₹1 Cr | 2020–23 | 15 | −3.04 (−0.5) | −5.37 (−0.9) | +0.20 (+0.1) |
| First sell over 0.05% of company | 2020–23 | 21 | −3.93 (−0.8) | −6.23 (−1.3) | −0.92 (−0.4) |
| | 2024–26 | 8 | +5.38 (+0.7) | +2.89 (+0.4) | +4.02 (+1.2) |
| First sell 20+ sessions into the hold | 2020–23 | 24 | −3.22 (−1.6) | −4.30 (−2.0) | +2.06 (+0.8) |
| | 2024–26 | 17 | −2.20 (−1.0) | −3.08 (−1.4) | −2.29 (−1.2) |

Two cross-checks:

- **Without the 30-day rearm** (2,022 overlapping positions), the first sell trails still-held
  positions by −7.9% (t −2.4) in 2020–23 but +0.3% (t 0.1) in 2024–26. The same pattern: it fails
  out of sample.
- **Looking at stocks instead of positions,** every sell in a stock that S1 holds, in band, at
  fixed horizons from the sell: −1.6% (−0.6) at 60 days in 2020–23 and +0.5% (+0.2) in 2024–26.
  The same sells in band but not held by S1 lose −3.5% in both periods. A recent insider buy
  roughly cancels the sell.

**Verdict: do not use sells as an S1 exit.** In 2024–26 no group shows a worse rest-of-hold that
is both significant and consistent with 2020–23. Exiting early would also pay an extra round
trip (about 1.1%) to redeploy the money. The one pattern consistent in both periods, a first
sell 20 or more sessions into the hold, was not chosen in advance and has only 17–24 cases. It
is a candidate to recheck on the full data, not a rule.

## 3. Recent sells as a veto on S1 entries

Here the sell comes before, or together with, the buy that triggers S1. Each entry's full
60-day hold is compared, against similar stocks, with entries that had no such sell.

| Veto (sells known by the buy) | Period | Entries vetoed | Vetoed, 60d vs similar | Kept | Gap (t) |
|---|---|---|---|---|---|
| Any sell, same day | 2020–23 | 35 (8%) | −5.18 | +6.50 | −11.68 (−3.4) |
| | 2024–26 | 14 (5%) | −11.19 | +3.44 | −14.63 (−3.2) |
| Any sell, prior 7 days | 2020–23 | 55 (12%) | −5.52 | +7.12 | −12.65 (−4.2) |
| | 2024–26 | 23 (8%) | −7.51 | +3.61 | −11.12 (−3.1) |
| Any sell, prior 30 days | 2020–23 | 71 (15%) | −2.82 | +7.16 | −9.98 (−3.7) |
| | 2024–26 | 30 (10%) | −5.56 | +3.68 | −9.24 (−2.9) |
| Any sell, prior 60 days | 2020–23 | 91 (20%) | −4.57 | +8.11 | −12.68 (−5.3) |
| | 2024–26 | 42 (14%) | −0.20 | +3.24 | −3.45 (−1.1) |
| **V1: promoter / group sold, 30 days** | 2020–23 | 43 (9%) | −3.39 | +6.55 | −9.94 (−3.1) |
| | 2024–26 | 18 (6%) | −7.18 | +3.39 | −10.57 (−3.0) |
| **V1 or V2 (recommended)** | 2020–23 | 50 (11%) | −4.63 | +6.86 | −11.50 (−3.7) |
| | 2024–26 | 23 (8%) | −6.62 | +3.54 | −10.15 (−2.8) |

**Robustness, without the 30-day rearm** (2,022 entries, overlapping):

| Veto | 2020–23 gap | 2024–26 gap |
|---|---|---|
| V1 or V2 | −10.18 (−5.8), 9% vetoed | −8.87 (−3.9), 5% vetoed |
| V1 alone | −9.69 (−5.4) | −8.34 (−3.8) |
| V2 alone | −8.59 (−3.8) | −13.86 (−3.5) |
| Any sell, prior 30 days | −8.66 (−4.7) | **−2.96 (−1.6)** |

So the broad rule ("any sell in 30 days") is fragile, while V1 and V2 hold in every version.
Sells by designated persons and others before the buy are not consistent: −10.9 (−2.5), then
−4.7 (−0.7), and +2.8 (+0.9) without the rearm. Directors and KMP are too few to judge (3–12
entries in 2024–26).

**Why V2 works:** most same-day cases are promoter families trading on both sides on the
market. In the 131 same-day cases (without rearm), promoter and promoter-group buys came to
about ₹1,118 Cr and their sells to about ₹1,121 Cr. In 23 cases the same person both bought and
sold. These are reshuffles, not conviction buys, and S1 should not treat them as buys.

**What the veto is worth:** in the S1 positions it removes 8–11% of entries. The kept entries
average +6.9% (2020–23) and +3.5% (2024–26) against similar stocks over 60 days, against +5.7%
and +2.8% for all entries. That is roughly +0.8 to +1.2 points per position. The backtest with
position limits is the real test, because vetoed slots get refilled by the next signal.

## 4. ESOP sells and sell size (Question 3)

ESOP-related means either of these:

- the filing's mode is `esop`, or
- a market sell by someone who acquired ESOP shares in the prior 365 days.

| Sell-days (all of the market), 60d vs similar | 2020–23 | 2024–26 |
|---|---|---|
| Only ESOP-related sells | −1.55 (−5.3), n 4,347 | −1.71 (−4.3), n 1,902 |
| ESOP-related and other sells | −3.05 (−5.3), n 1,696 | −4.84 (−6.6), n 455 |
| Only other sells | −1.56 (−5.8), n 9,403 | −1.02 (−3.4), n 5,589 |

- **Across the market, ESOP sells are not noise.** They predict about the same small drift as
  other sells. Days with both kinds of selling are worse.
- **In S1 names they barely occur.** Only 5 of 767 S1 entries had an ESOP-only sell in the prior
  30 days. During the hold, ESOP-only sell-days were followed by better-than-average returns
  (+0.3%, then +6.1%, from 22 and 12 cases).
- **Recommendation: exclude ESOP sells from the veto.** There is no evidence they help there,
  and they are routine compensation sales.
- **Size:** across the market, sells under ₹10 lakh predict −2.6% and −3.1% at 60 days, the same
  as or worse than larger sells. Sells over ₹10 Cr predict nothing in 2024–26; these are often
  block sales to institutions. Within the veto, sells under ₹10 lakh are too few to test (3–14
  entries), and V1 with a ₹10 lakh floor gives the same gap (−10.5, −11.5). **No minimum size is
  needed.**

## Caveats

- **Small samples in the veto test:** 18–23 vetoed entries in 2024–26. The gap is large and
  significant in both periods and both versions, but its true size is uncertain. Treat −10% as
  an upper bound and expect −3% to −8% live.
- **The window was chosen with both periods visible.** The 30-day window and the V1/V2 split
  were picked after seeing 2020–23 and 2024–26 together. V2 ("any sell, same day") and the
  30-day window were both strong in 2020–23 on their own, but the split is not a clean holdout.
- **The S1 rebuild is approximate:** no pledge veto and no ₹10 price floor; the median daily
  value comes from the exchange's turnover; and market cap before February 2024 is carried
  forward from half-yearly lists.
- **The yardstick is slightly generous.** On 20,000 random stock-days the similar-stocks measure
  averages +0.6% at 60 days, because peers are trimmed at 1%/99% and the stock is not. Sell
  effects are, if anything, understated by about that much.
- **Overlapping 60-day windows flatter the t-statistics a little.**
- This is the rehearsal store. NSE insider data, the input here, is complete. Same-day
  aggregation uses the latest disclosure time of the day as the entry time, so it never looks
  ahead.

## Reproduce

```
S=<scratch dir>
uv run python research/insider_sells/build.py data/research/rehearsal.duckdb $S/panel.npz $S/sells.parquet
uv run python research/insider_sells/analyse.py $S/sells.parquet mar      # or ar
uv run python research/insider_sells/s1_exit.py data/research/rehearsal.duckdb $S/panel.npz $S/sells.parquet $S/s1      # add 0 for no rearm
uv run python research/insider_sells/veto.py $S/s1_positions.parquet $S/sells.parquet
```

Run each inside `systemd-run --user --scope -p MemoryMax=3G`. Peak memory is under 3 GB, and the
build takes about a minute.
