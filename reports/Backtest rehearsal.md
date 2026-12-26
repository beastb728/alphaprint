# Backtest rehearsal (26 December 2026)

A full run of the India pipeline (merge → signals → backtest → event study) on copies of the
stores, made while the filings backfill was still running. Its job was to find bugs before the
real run. It also gives a first look at the result.

## Data used

- Market, crypto and signals stores: complete.
- Filings store: a read-only copy taken mid-backfill. NSE insider (PIT) and takeover (SAST)
  filings, CRISIL ratings and SEBI orders cover 2020–2026. BSE announcements, which feed S2
  preferential allotments and auditor resignations, only go back to 20 August 2021.
- Market cap only from February 2024 onward (a backfill is in progress).
- S8 and S9 off, as decided after the first studies.

## Bugs found and fixed

| Problem | Fix |
|---|---|
| Signals run killed for lack of memory on a 15 GB machine once 1.7M BSE announcements were in the store: the run loaded every event with its payload just to learn ISIN↔symbol pairs | `Store.identifier_pairs` reads the pairs in SQL; peak memory 5.9 GB, run takes 4 minutes |
| S5 crashed on an off-scale grade (`AAA+`) in a CRISIL record | Off-scale grades count as unknown |

Merge of all five stores: about 45 seconds, and ownership rules held. Backtest: 40 seconds.

## Signals produced (2020-01-01 to 2026-12-24)

| Signal | Kind | Count |
|---|---|---|
| S1 insider buys | entry | 1,078 |
| S2 promoter preferential allotments | entry | 43 (from Dec 2021 only) |
| S3 surveillance | veto | 76,828 |
| S4 anchor lock-in | veto | 667 |
| S5 ratings | veto + exit | 1,164 each |
| S6 pledges / SEBI orders | veto | 9,376 |

## First result

Backtest with the default settings: ₹10 lakh, 20 positions, 40-day hold.

| | Strategy | Equal-weight universe | Nifty 50 |
|---|---|---|---|
| CAGR after costs and tax | 6.4% | 25.6% | 11.0% |
| Max drawdown | −40.6% | −42.9% | −38.4% |

Costs and slippage take 3.8% a year and tax takes 2.2%. Before costs the strategy made 12.3%.

Event study of the entries, measured against the equal-weight universe from the next open:

| Horizon | S1 mean abnormal return | t | S2 mean abnormal return | t |
|---|---|---|---|---|
| +1 day | +0.50% | 5.7 | +1.06% | 1.6 |
| +5 days | +0.63% | 2.4 | +1.00% | 1.0 |
| +20 days | +0.29% | 0.8 | +3.73% | 2.0 |
| +60 days | −1.21% | −1.3 | +0.82% | 0.3 |

## What it means

- S1 as built carries real information, but it is small and short-lived: about half a percent
  in the first days, gone by 20 days and negative by 60. A round trip costs about 1.2%, so after
  costs it loses money at every horizon. The 40-day default hold sits in the fading part.
- S2 looks better (+3.7% at 20 days), but 43 events is too few to trust. The full BSE history
  should roughly double the sample.
- The real run after the backfill will change S2 and the announcement-based signals. S1 will
  barely change, because its NSE data is already complete.

## Open questions for the next step

- Which kinds of insider buy carry the edge: promoter versus director, open-market versus
  other modes, size relative to market cap, several insiders buying together, or small versus
  large companies?
- Is a shorter hold, or holding only the strongest subset, enough to clear costs?
- Does the edge survive once the market-cap history is complete and illiquid stocks are
  filtered out properly?
