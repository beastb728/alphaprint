# Auditor resignations: no usable edge

**Verdict: don't add a signal.** NSE stocks whose auditor resigns do not underperform similar stocks over the next 1 to 60 trading days, in either period. Hardly any S1 buys would be affected by a veto anyway.

## Data

- **Events:** 2,486 BSE "Resignation of Statutory Auditors" announcements from 2020 to 2026. They collapse to 2,383 stock-days in 1,446 companies.
- **Which ones count:** only 464 of those companies trade on NSE. The rest are BSE-only micro caps that Alphaprint can't trade. That leaves **453 events** with a price on the entry day.
- **How returns are measured:**
  - Entry at the next open after the announcement.
  - Each stock is compared with stocks of the same size and the same 63-session trend on the same day.
  - t-statistics in brackets are clustered by date.
  - Returns are trimmed at the 1% and 99% levels.
- **Scripts:** `research/auditors/` (`build.py`, `control.py`, `analyse.py`).

## Results against matched peers

| Period | Events | +1 day | +5 days | +20 days | +60 days |
|---|---|---|---|---|---|
| 2020–23 | 211 | −0.3% (−1.4) | −0.3% (−0.6) | +1.0% (+0.7) | −1.6% (−0.6) |
| 2024–26 | 242 | −0.2% (−0.8) | −0.8% (−1.6) | −0.3% (−0.3) | +4.8% (+1.6) |

The market barely reacts. There is a −0.2% to −0.8% drift over the first week that isn't significant, and nothing after that.

**Breakdowns.** None of these splits holds in both periods: company size, liquidity, first resignation versus a repeat, or the reason given.

- **Reasons:** about 90% of announcements give no reason in their text. The reason sits in the PDF letter, which isn't parsed. The "pre-occupation, eligibility or fees" group fell 11.9% (t −2.9) in 2020–23, but that is only 12 events, plus 4 events in 2024–26.
- **Prior fall:** stocks that had already fallen more than 20% lost a further 14.6% (t −3.2) in 2020–23, from only 18 events. They gained 6.8% in 2024–26.
- **Red-flag wording** (non-cooperation, information not given, fees unpaid): 7 events in total, too few to judge.

## As a veto on S1

Only 19 of the 710 S1 entries (10 stocks) had an auditor resignation in the previous 180 days. S1's own filters (₹500–2,000 Cr, at least ₹1 Cr a day, no fall over 30%) already keep out most of the small, shaky companies where resignations cluster.

## Possible follow-up (not planned)

Parse the resignation letters (the PDFs) for the stated reason. SEBI has required since 2019 that a mid-term resignation give its reason, and red-flag reasons may matter. The evidence above suggests few events, though, and most of them in stocks S1 never buys.
