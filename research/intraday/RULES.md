# Intraday account: proposed rule set (draft for approval)

Status: **approved 30 Dec 2026 with the defaults in section 4.** The rules are now fixed. We do
not tune them on the data we test them on.

This is research on paper money only. It is not advice to buy or sell anything.

## 0. The account and the ground rules (same for every rule)

**Money.** ₹1,00,000 of paper money, kept fully apart from S1. It has its own store,
`data/dev/intraday.duckdb`, with tables named `id_*`. S1's `bt_paper_*` tables are never
touched. Every position is opened and closed on the same day; nothing is held overnight.

**One pot, two sessions.** Indian trades run 9:15–15:30 IST. Crypto trades run 20:00–02:30 IST
(see 0.4). The two sessions never overlap, so the same ₹1 lakh serves both.

### 0.1 Position size

- **Risk per trade: 0.5% of the account (about ₹500).** Quantity = ₹500 ÷ (entry price − stop
  price). A tight stop means more shares; a wide stop means fewer.
- **At most ₹25,000 in one position. No leverage**, even though Indian brokers offer 5× on
  intraday trades.
- **At most 4 positions open at once**, across all rules.
- **Daily loss limit: −₹1,500.** Once the day's closed losses reach this, no new trades that day.

### 0.2 How a fill is simulated (no peeking)

- A rule decides at the **close** of a bar. The fill is at the **open of the next bar**, plus
  slippage. We never trade at a price that was only visible in hindsight.
- If one bar touches both the stop and the target, we **assume the stop was hit first**
  (the pessimistic choice).
- Each rule has an end-of-day exit, and nothing stays open past it.

### 0.3 Fees and slippage

**India (NSE intraday, Zerodha-style schedule, late 2026):**

| Charge | Rate |
|---|---|
| Brokerage | 0.03% of value or ₹20 per order, whichever is lower |
| STT | 0.025% on the sell side only |
| NSE transaction charge | 0.00297% both sides |
| Stamp duty | 0.003% on the buy side only |
| SEBI fee | ₹10 per crore |
| GST | 18% on brokerage + transaction charge + SEBI fee |

A ₹25,000 round trip costs about **₹26.5, or 0.11%**. **Slippage** on Nifty 100 stocks: 5 bps
(0.05%) on entries and target exits, 10 bps on stop exits, because stops fill in a rush. So a
full round trip costs about **0.21–0.26%** before the trade makes anything. Intraday profit is
taxed as speculative income at your slab rate. Results are shown before tax, with a note.

**Crypto:**

| Item | Base case | Stress case |
|---|---|---|
| Fee per side | 0.10% (Binance taker) | 0.30% (Indian exchange plus 18% GST) |
| Slippage | 2 bps on entries, 5 bps on stops (BTC/ETH); 5 and 10 bps on other coins | same |

A full round trip costs about **0.24%** (BTC/ETH, base case). Tax: 30% on each profitable
trade, losses cannot be set off, and 1% TDS on sells. These are the same rules S1's crypto
work uses. Results are shown both before and after that tax. For intraday crypto the tax
alone can turn a small edge into a loss.

### 0.4 Markets and windows

- **India:** Nifty 100 stocks (current members) plus the NIFTYBEES index ETF. Market hours are
  9:15–15:30 IST. Brokers force-close intraday positions around 15:20, so **every India rule is
  flat by 15:15.**
- **Crypto:** BTC, ETH, SOL, BNB, XRP and DOGE. The window is **14:30–21:00 UTC (20:00–02:30
  IST)**. That is US stock-market hours, when crypto trading is busiest, and it never overlaps
  the India session. Everything is flat by 21:00 UTC. Shorts are simulated as perpetual-futures
  shorts at the same fees. Funding (paid once a day at 16:00 UTC inside the window, usually
  about 0.01%) is charged.

### 0.5 Free data, checked today (30 Dec 2026)

| Data | What is free | Checked |
|---|---|---|
| Indian 1-minute bars (Yahoo) | about the **last 30 days** (7 days per request) | yes: RELIANCE.NS, 1,500 bars from 22–28 days ago |
| Indian 5-minute bars (Yahoo) | about the **last 60 days** | yes: 4,456 bars |
| Crypto 1-minute bars (data.binance.vision) | **2017/2020 to now**; SOL from Aug 2020 | archive reachable |
| Binance perp funding, open interest (5-minute) | years; partly in `data/dev/crypto.duckdb` already | sibling crypto work |
| BSE filings with exact dissemination time | **2020 to now**, about 260 market-hours filings a day | `data/dev/filings.duckdb` |
| binance.com / api.binance.com | **blocked by the ISP**; we do not route around it | sibling note |

So the India tests run on about 60 days of 5-minute bars plus 30 days of 1-minute bars. That is
**one market mood**, so treat it as a first look, not proof. The nightly archive (section 4)
fixes this over time. Crypto has six years of history, so it is the stronger test.

### 0.6 How a rule earns paper trading

All of these must hold, after fees:

1. It made money overall.
2. It made money in **both halves** of the test period, not just one lucky stretch.
3. It had at least **100 trades** (India) or **300 trades** (crypto).
4. Profit factor ≥ 1.2: total profit ÷ total loss.
5. Worst peak-to-trough drop below ₹10,000.
6. Crypto only: the last 18 months (Jul 2025 – Dec 2026) are held back and run **once, at the
   end**, untouched by any tuning.

We are testing about ten rules, so one may look good by pure luck. That is why the bar is high.

---

## 1. The four standard rules

### R1. Opening range breakout (15-minute range)

| | India | Crypto |
|---|---|---|
| Opening range | high and low of 9:15–9:30 | high and low of 14:30–14:45 UTC |
| Entries allowed | 9:30–11:30 | 14:45–17:00 UTC |
| Flat by | 15:15 | 21:00 UTC |

- **Filters:** the range is 0.25–2.0% of price wide. First-15-minute volume is ≥ 1.5× its
  20-day average for the same 15 minutes. These filters keep the breakouts that have real
  interest behind them.
- **Entry:** the first 1-minute bar that **closes above** the range high → buy at the next
  open. The first bar that closes **below** the range low → short. One entry per instrument per
  day, and no re-entry after a stop.
- **Stop:** the other side of the range. If the range is wider than 1%, the stop sits at the
  range midpoint instead.
- **Exit:** a target of 2× the risk, otherwise flat at end of day.
- **Data:** India uses 5-minute bars for the 60-day history (the 15-minute range fits whole 5-minute
  bars) and 1-minute bars for the 30 days we have. Crypto uses 1-minute bars, 2020–2026.

### R2. Intraday momentum (first 30 minutes predicts the last 30)

This is based on a published US study, Gao, Han, Li and Zhou (2018). Evidence outside the US
is mixed, which is exactly why we test it.

- **Signal, India:** the return from yesterday's close to 9:45. Instrument: NIFTYBEES (main
  test); each Nifty 100 stock as a second test.
- **Signal, crypto:** the return from 14:30 to 15:00 UTC.
- **Entry:** if the signal is at least +0.25% (ETF/BTC/ETH) or +0.5% (single stocks/other
  coins), buy. If it is at least that far negative, short. Because of the 15:20 forced close,
  the India "last 30 minutes" becomes **14:45–15:15**. Crypto enters at 20:30 UTC.
- **Stop:** 0.3% (ETF, BTC, ETH) or 0.6% (stocks, other coins) from entry.
- **Exit:** 15:15 India, 21:00 UTC crypto.
- **Data:** NIFTYBEES and stocks on 5-minute bars for 60 days. Crypto 1-minute bars for six
  years, which gives about 1,500 days per coin.

### R3. VWAP pullback

VWAP is the day's average price weighted by volume: roughly, what the typical buyer paid today.

- **Trend day (long side):** by 10:15 (crypto: 15:30 UTC), the price spent at least 80% of the
  first hour's 1-minute bars **above** VWAP and is up at least 0.75% on the day. The short side
  is the mirror image.
- **Entry:** from 10:15 to 14:00 (crypto: 15:30–19:30 UTC), a 1-minute bar dips to or through
  VWAP and **closes back above it** → buy at the next open. At most 2 entries per instrument per
  day.
- **Stop:** 0.05% below the low of the bar that touched VWAP. The minimum risk is 0.2%.
- **Exit:** 2× risk target, otherwise 15:15 / 21:00 UTC.
- **Data:** needs 1-minute bars to see the touch, so India is limited to **30 days** now and
  grows with the archive. A 5-minute version runs on the 60 days but is coarser. Crypto: six
  years.

### R4. Gap fade (India only)

Crypto trades 24 hours a day, so it has no opening gaps.

- **Gap:** today's open vs yesterday's close, **between 1% and 3%**, up or down. Bigger gaps
  usually come with real news and tend to keep going.
- **Skip the stock if:**
  - it had an exchange filing between yesterday 15:30 and today 9:15 (from the filings store);
    real news gaps tend not to fade;
  - it is a results day;
  - it has a corporate action that day (ex-dividend, split).
- **Entry:** if by 9:30 the price is back below the open (gap up) or above it (gap down), the
  gap is failing → short the gap-up, or buy the gap-down, at the next open.
- **Stop:** 0.1% beyond the 9:15–9:30 extreme.
- **Exit:** target halfway back to yesterday's close, otherwise 15:15.
- **Data:** 5-minute bars, 60 days, Nifty 100. The filings and corporate-action filters use
  stores we already have.

---

## 2. New rules of our own

A plain truth first: **we will never be faster than high-frequency firms.** They react in
microseconds; our replay enters about 2 minutes after an event. So a rule can only work if:

- the move keeps going for 30+ minutes after the first jump, which happens when the news is
  in places big desks ignore, such as mid-cap filings or Korean retail flows; or
- the trade is too small to interest a big firm (₹25,000 is invisible).

### Ranked by how testable each one is right now

| Rank | Rule | Market | Testable now? | Free history |
|---|---|---|---|---|
| 1 | **N5 Liquidation snap-back** | crypto | **yes, fully** | 2020–2026, 1-minute bars + 5-minute open interest |
| 2 | **M1 Funding-settlement drift** (new idea) | crypto | **yes, fully** | 2020–2026 |
| 3 | **N1 Filing shock** | India | **yes, roughly** | filings since 2020, but prices only 60 days |
| 4 | **M2 Korea premium spike** (new idea) | crypto | probably; need to confirm Upbit's terms and access | about 1 year is practical |
| 5 | **M3 Expiry-day pin** (new idea) | India | yes, but tiny | about 12 expiries in 60 days |
| 6 | **N2 Circuit-limit magnet** | India | partly | 60 days; smaller, thinner stocks |
| 7 | **N6 Exchange listing announcements** | crypto | partly | Upbit notice archive (to confirm); Binance's page is blocked |
| 8 | **N4 News headlines (RSS)** | India | no; record from today | about 6 months before a first test |
| 9 | **N7 CryptoPanic news** | crypto | no; needs **your** free API key | free tier has almost no history |
| 10 | **N3 Index-inclusion closing flows** | India | not as an intraday rule | next event March 2027 |

### N5. Liquidation snap-back (crypto): rank 1

When leveraged traders are force-sold, the price drops fast and then often bounces partway back.

- **Trigger:** inside the window, the price falls at least 2.0% (BTC/ETH) or 3.5% (other coins)
  within 5 minutes. Volume is ≥ 5× its 24-hour average per minute. Where 5-minute open-interest
  data exists, open interest also fell ≥ 3%; that is the sign that positions were wiped out
  rather than ordinary selling.
- **Entry:** the first 1-minute bar that **closes higher** after the drop → buy at the next open.
  Sharp spikes up (short squeezes) get the mirror trade: a short.
- **Stop:** 0.3% below the cascade low. **Target:** half the drop retraced. **Time stop:** 60
  minutes.
- **Data:** 1-minute bars (Binance archive) plus futures open interest (Binance archive "metrics"
  files, partly collected already). The direct liquidation feed is on the blocked API, so we use
  the price and open-interest proxy.
- **Expect:** perhaps 20–60 events a year across six coins. Rare but clean.

### M1. Funding-settlement drift (crypto, new idea): rank 2

Perpetual futures pay "funding" between longs and shorts at 00:00, 08:00 and 16:00 UTC. When
funding is very high, the crowd is heavily long. Some longs close just before 16:00 to avoid
paying, which pushes the price down in the last half hour before it.

- **Trigger:** the funding rate due at 16:00 UTC is in the top 5% of the last 90 days → short
  at 15:30 UTC. If it is in the bottom 5% (shorts paying), buy instead.
- **Exit:** 16:05 UTC. **Stop:** 0.5%.
- **Data:** funding history (BTC/ETH already in the crypto store; other coins on the Binance
  archive) plus 1-minute bars, 2020–2026.
- **Why it might work:** it is a forced, scheduled flow that is too small for big desks to farm.

### N1. Filing shock (India): rank 3

Companies file material news on the exchange during market hours. We know the exact second each
filing went public. Mid-cap filings get less attention, so the price may adjust over minutes
rather than seconds.

- **Universe:** wider than Nifty 100, because shocks matter most in mid caps. Any NSE stock with
  a median daily traded value ≥ ₹20 crore (liquid enough for a ₹25,000 order).
- **Trigger:** a BSE filing disseminated between 9:20 and 14:45 in these categories:
  - Result;
  - board-meeting outcome (dividend, buyback, fund-raise);
  - order win or acquisition (from Company Update text);
  - insider/SAST.
- **Entry:** wait 2 minutes. If the price has moved ≥ +1.0% from the last trade before the
  filing and that minute's volume is ≥ 3× normal → buy. If it moved ≤ −1.0% → short. We
  **follow** the move. A "fade" version is reported only as a side note, so we don't pick the
  winner afterwards.
- **Stop:** the pre-filing price. **Exit:** 30 minutes after entry, a 2× risk target, or 15:15,
  whichever comes first.
- **Data:**
  - filings since 2020, with times to the millisecond;
  - prices: only 60 days of 5-minute bars, so historical entries fill at the first 5-minute bar
    that starts ≥ 2 minutes after the filing (up to 7 minutes late, a pessimistic test);
  - the 1-minute archive makes this sharper every month.
- **Needs:** the nightly archive to cover these ~300 liquid stocks, not just Nifty 100 (see
  question 4).

### M2. Korea premium spike (crypto, new idea): rank 4

Korean retail traders on Upbit sometimes rush in, and Upbit's price jumps above the world price
(the "kimchi premium"). A sudden widening has tended to lead Binance's price for some minutes.

- **Trigger:** premium = Upbit KRW price ÷ (Binance USDT price × Upbit USDT/KRW price). If it
  rises ≥ 1.5 points within 10 minutes → buy on Binance prices. Exit after 30 minutes, stop
  0.6%.
- **Data:** Upbit's public minute candles. First I must confirm the site is reachable from
  here and that its terms allow this. Pulling years is about 16,000 requests per coin, so we
  would take about 1 year, slowly.

### M3. Expiry-day pin (India, new idea): rank 5

Nifty weekly options expire on Tuesdays. On expiry afternoon, option sellers' hedging tends to
pull the index toward the strike with the most open contracts.

- **Trigger:** at 13:30 on expiry day, Nifty is more than 0.4% away from the strike with the
  most open interest (from the previous day's NSE F&O bhavcopy: one end-of-day file per day).
- **Entry:** trade NIFTYBEES toward that strike. **Exit:** 15:15. **Stop:** 0.4%.
- **Data:** Nifty bars from Yahoo; the bhavcopy from NSE archives (one small file a day, well
  within NSE's limits). 60 days gives only about 12 expiries, so this is a slow-build rule.

### N2. Circuit-limit magnet (India): rank 6

Stocks with a fixed daily limit (5/10/20%) can get "pulled" to the upper limit once they are
close: buyers rush in before trading locks.

- **Catch:** Nifty 100 stocks are almost all F&O stocks, which have **no fixed limit**. This rule
  only works in smaller, thinner stocks.
- **Universe:** stocks with a 10% or 20% band and a median daily traded value ≥ ₹5 crore.
- **Trigger:** between 10:00 and 14:30, the price comes within 2% of the upper band on rising
  volume → buy.
- **Exit:** just under the band (band − 0.1%), or 15:15. **Stop:** 1.5%.
- **Long side only.** A stock locked at its **lower** limit cannot be sold, which would force an
  overnight hold.
- **Slippage:** 25 bps on entry and 40 bps on stops; the order book is thin near a limit.
- **Data:** NSE's daily price-band file (one file a day) plus Yahoo bars for these stocks.

### N6. Exchange listing announcements (crypto): rank 7

- **Sources:**
  - **Binance's announcement page is blocked here**, and we won't route around that.
  - Coinbase posts on its blog and X, with no clean archive.
  - **Upbit's notice board** is the best bet. Its notices carry timestamps going back years;
    reachability and terms still need confirming.
- **Trigger:** Upbit announces a new KRW market for a coin that already trades on Binance.
- Two versions, both fixed now:
  - **A (follow):** buy 2 minutes after the notice, exit at 30 minutes, stop 5%.
  - **B (fade):** if the coin is already up ≥ 15% at 2 minutes, short it, exit at 60 minutes,
    stop 5%.
- **Honest note:** bots buy within a second. By minute 2 the jump is usually done, and
  version B may be the real edge.
- **Window exception:** listings happen at any hour, so this rule would ignore the 20:00–02:30
  window.
- **Data:** Binance 1-minute bars (have) plus the Upbit notice archive (to build). Perhaps
  50–150 events since 2020.

### N4. News headlines from free RSS (India): rank 8

- **Start now, test later:** a small recorder polls Moneycontrol, ET Markets, Livemint and
  Business Standard RSS every 5 minutes during market hours and saves each headline with the
  **time we first saw it**.
- **Most Indian market news repeats an exchange filing minutes later,** so it overlaps N1. The
  useful part is news that is **not** a filing: broker upgrades and downgrades, government
  policy, block deals.
- **Rule (to test after about 6 months):** a market-hours headline naming a Nifty 100 company
  with "upgrade", "downgrade", "block deal" or a policy keyword is treated like N1.
- **Caveat:** the recorder only sees headlines while the laptop is on. At night it is off, so
  daytime gaps are likely.

### N7. CryptoPanic news (crypto): rank 9

- The free API needs an account and key, and **you would have to create it**; I won't sign up
  on your behalf.
- The free tier keeps almost no history, so this too is record-now, test-later.
- Most items are reposts of tweets that the price already reacted to.
- **My suggestion: drop it** unless you want it.

### N3. Index-inclusion closing flows (India): rank 10. Suggest moving it out of intraday.

- Index funds buy newly included stocks at the **closing price** on the effective day.
- NSE's closing price is the average price from 15:00 to 15:30. Our intraday positions must be
  closed by 15:15–15:20, so **an intraday trade cannot capture that flow.**
- The known edge is in the **days between announcement and effective day**, which is a
  multi-day trade.
- The next event is March 2027, and past events have no free intraday history.
- **My suggestion:** turn it into a daily-bar study in the S1-style research instead.

---

## 3. What Phase 1 builds (after you approve)

- `src/alphaprint/intraday/`:
  - the ₹1 lakh account;
  - the bar-by-bar replay engine (fills, fees, stops, the daily loss limit);
  - the four standard rules;
  - data collectors;
  - an `alphaprint intraday ...` CLI group.
- `tests/intraday/`: unit tests, especially for fees, the "stop first" rule and no peeking.
- `research/intraday/`: the backtest scripts. `reports/Intraday standard rules.md` holds the
  results after fees, in the same style as the other reports.
- **Crypto history:** 1-minute bars for six coins from data.binance.vision, about 1 GB in DuckDB.
  Raw zips stay local under `data/raw/intraday/`.
- **India history now:** 60 days of 5-minute bars and 30 days of 1-minute bars for Nifty 100 +
  NIFTYBEES, from Yahoo: a few hundred requests, once.
- **Nightly India archive:** each weekday evening, fetch the day's 1-minute bars (about 100
  requests, spaced out). It will be its **own** small timer, `alphaprint-intraday.timer`, kept
  apart from S1's. **I will not add it without your OK** (question 5).
- Heavy jobs run under the 5 GB memory cap. Nothing touches S1, `scripts/daily.sh`, its timer or
  the dashboard.

Phase 2 (N1, N5, M1 and whichever others you keep) starts after you have seen the Phase 1
results.

## 4. Decisions (approved 30 Dec 2026)

1. R1–R4 as written.
2. Crypto window 20:00–02:30 IST (14:30–21:00 UTC).
3. Shorts allowed: India intraday shorts; crypto shorts via perpetual futures at the same fees.
4. The nightly archive covers Nifty 100 + NIFTYBEES + the other liquid NSE stocks (median daily
   traded value ≥ ₹20 crore), about 300 symbols.
5. A separate `alphaprint-intraday.timer` runs the archive, apart from S1's timer.
6. Keep N5, M1, N1, M2, M3, N2, N6 and N4 (recorder only) for Phase 2. Drop N7 (CryptoPanic).
   Move N3 (index inclusion) to a daily-bar study.

## 5. When several rules pass: run them side by side

- **Each rule is its own strategy, with its own name** (I1–I4 for R1–R4; new ones follow), so
  they never mix with S1–S8.
- **Every rule that passes the section 0.6 bar goes to paper trading,** not just the best one.
- **First, a combined replay.** All the survivors run together on history: one ₹1 lakh account
  with the shared limits (4 positions, 0.5% risk each, ₹1,500 daily loss stop). If two rules
  mostly fire on the same days in the same direction, they are the same bet twice, and only the
  stronger one is kept.
- **The survivors share the pot but keep separate scorecards:** trades, profit and worst drop,
  per rule.
- **Priority:** when the 4 slots are full, the rule with the better backtest profit factor gets
  the next slot. The order is fixed before paper trading starts.
- **Rules are never merged into one combined rule.** A blend gets tuned until it fits the past.
  A combination can be tested later as a new rule of its own, against the same bar.
- **Pruning:** after 50 paper trades, a rule that is clearly worse than its backtest is switched
  off.
