"""Seed generator for `unlocks.csv`: vesting rules from public documents, expanded to dated rows.

`unlocks.csv` is the source of truth and may be edited by hand; this script only documents how
the seed rows were derived and regenerates them:

    uv run python -m alphaprint.crypto.data.seed_unlocks > src/alphaprint/crypto/data/unlocks.csv

Conventions
- pct_supply is percent of TOTAL (max/genesis) supply, as vesting documents state it.
- category: team (core contributors, founders, employees, advisors, the issuing company),
  investor (seed/private/strategic sales), ecosystem (treasury, ecosystem growth, publisher
  rewards), other (escrow releases and anything else).
- known_since: the date the schedule was public (token launch or the announcement that set it).
- superseded_on: the date a later announcement cancelled or moved the row. S7 ignores a row
  from that date on, so a backtest sees only the schedule that was public at the time.
- Continuous (per-block or daily) linear vesting is aggregated into one row per month and said
  so in `note`. Amounts marked "derived" are computed from the allocation and vesting terms.
"""

from __future__ import annotations

import csv
import sys
from dataclasses import dataclass
from datetime import date

from dateutil.relativedelta import relativedelta

COLUMNS = ["token", "date", "amount", "pct_supply", "category", "source_url", "known_since",
           "superseded_on", "note"]


@dataclass(frozen=True)
class Rule:
    token: str
    total_supply: float
    category: str
    first: date
    amount: float
    count: int = 1  # number of monthly rows starting at `first`
    source_url: str = ""
    known_since: date | None = None
    superseded_on: date | None = None
    note: str = ""
    month_end: bool = False  # True: rows on the last day of each month


def _dates(rule: Rule) -> list[date]:
    out = []
    for i in range(rule.count):
        d = rule.first + relativedelta(months=i)
        if rule.month_end:
            d = (d.replace(day=1) + relativedelta(months=1)) - relativedelta(days=1)
        out.append(d)
    return out


ARB_DOC = "https://docs.arbitrum.foundation/airdrop-eligibility-distribution"
ARB_NEWS = ("https://unchainedcrypto.com/"
            "arbitrum-to-unlock-2-billion-in-arb-tokens-to-offchain-labs-on-saturday/")
OP_CLIFF = "https://cointelegraph.com/news/optimism-unlock-millions-op-token-may-price-pressure"
OP_MONTHLY = "https://www.cryptopolitan.com/optimism-unlocks-over-31-million-op/"
APT_DOC = "https://aptosfoundation.org/currents/aptos-tokenomics-overview"
APT_NEWS = "https://www.theblock.co/post/267171/aptos-token-unlock-200-million-usd"
TIA_DOC = "https://docs.celestia.org/learn/tia"
TIA_NEWS = ("https://www.theblock.co/news/markets/2024-09-29-october-preview-celestia-set-to-"
            "unlock-1-billion-in-tokens-alongside-these-projects-318599")
PYTH_NEWS = ("https://www.theblock.co/post/291313/may-preview-1-25-billion-pyth-unlock-leads-"
             "major-token-unlocks-from-avalanche-aptos-arbitrum-and-more")
ENA_DOC = "https://docs.ethena.fi/ena/tokenomics"
ENA_BUYOUT = ("https://www.fxstreet.com/cryptocurrencies/news/ena-jumps-over-20-as-ethena-"
              "pushes-to-end-investor-unlock-overhang-202608280244")
STRK_NEWS = "https://decrypt.co/218626/starknet-ethereum-scaler-revises-token-unlock-schedule"
STRK_ORIG = ("https://www.theblock.co/amp/post/277491/core-contributors-investors-to-unlock-1-3-"
             "billion-of-starknet-tokens-just-two-months-after-it-becomes-tradable")
DYDX_DOC = "https://dydx.foundation/blog/update-on-dydx-unlock"
DYDX_DELAY = ("https://www.theblock.co/post/205440/"
              "dydx-pushes-back-token-unlocks-for-investors-to-december-from-february")
APE_NEWS = "https://chainpulse.substack.com/p/chainpulse-token-report-ape"
APE_SPLIT = "https://en.coin-turk.com/?p=130993"
JUP_DOC = "https://docs.jup.ag/user-docs/more/jup-token/tokenomics"
JUP_TRACK = "https://defillama.com/unlocks/jupiter"
XRP_DOC = "https://ripple.com/insights/ripple-escrows-55-billion-xrp-for-supply-predictability/"

OP_SUPPLY = 4_294_967_296.0
M = 1_000_000.0

RULES: list[Rule] = [
    # ARB: team/advisors 26.94%, investors 17.53% of 10B; 1-year cliff (25%) on 2024-03-16,
    # then 36 monthly unlocks of 92.65M (56.13M team + 36.52M investors) to 2027-03-16.
    Rule("ARB", 10e9, "team", date(2024, 3, 16), 673.5 * M, 1, ARB_NEWS, date(2023, 3, 16)),
    Rule("ARB", 10e9, "investor", date(2024, 3, 16), 438.25 * M, 1, ARB_NEWS, date(2023, 3, 16)),
    Rule("ARB", 10e9, "team", date(2024, 4, 16), 56.125 * M, 36, ARB_DOC, date(2023, 3, 16),
         note="derived: remaining 75% of 2.694B over 36 months"),
    Rule("ARB", 10e9, "investor", date(2024, 4, 16), 36.52 * M, 36, ARB_DOC, date(2023, 3, 16),
         note="derived: remaining 75% of 1.753B over 36 months"),
    # OP: core contributors 19%, investors 17%; 1-year cliff 2023-05-31 (204M + 182.5M), then
    # 31.34M at each month end to 2026-05-31, split by the remaining allocations.
    Rule("OP", OP_SUPPLY, "team", date(2023, 5, 31), 204.0 * M, 1, OP_CLIFF, date(2022, 5, 31)),
    Rule("OP", OP_SUPPLY, "investor", date(2023, 5, 31), 182.5 * M, 1, OP_CLIFF,
         date(2022, 5, 31)),
    Rule("OP", OP_SUPPLY, "team", date(2023, 6, 30), 16.55 * M, 36, OP_MONTHLY,
         date(2022, 5, 31), month_end=True,
         note="31.34M monthly total; team share derived (52.8% of remaining allocation)"),
    Rule("OP", OP_SUPPLY, "investor", date(2023, 6, 30), 14.79 * M, 36, OP_MONTHLY,
         date(2022, 5, 31), month_end=True,
         note="31.34M monthly total; investor share derived (47.2% of remaining allocation)"),
    # APT: core contributors 19%, investors 13.48% of 1B genesis; 12-month cliff after the
    # 2022-10-12 mainnet, then 6.25%/month for months 13-18 and 1/48 per month to month 48,
    # on the 12th.
    Rule("APT", 1e9, "team", date(2023, 11, 12), 11.875 * M, 6, APT_NEWS, date(2022, 10, 19)),
    Rule("APT", 1e9, "investor", date(2023, 11, 12), 8.423 * M, 6, APT_NEWS, date(2022, 10, 19)),
    Rule("APT", 1e9, "team", date(2024, 5, 12), 3.958 * M, 30, APT_DOC, date(2022, 10, 19),
         note="1/48 per month; one report says the last insider release was 2026-09-12"),
    Rule("APT", 1e9, "investor", date(2024, 5, 12), 2.807 * M, 30, APT_DOC, date(2022, 10, 19),
         note="1/48 per month; one report says the last insider release was 2026-09-12"),
    # TIA: core contributors 17.64%, seed 15.90%, series A/B 19.67% of 1B; 33% at one year
    # (2024-10-30), then linear: backers over year 2, core contributors over years 2-3.
    Rule("TIA", 1e9, "team", date(2024, 10, 30), 58.2 * M, 1, TIA_NEWS, date(2023, 10, 31)),
    Rule("TIA", 1e9, "investor", date(2024, 10, 30), 117.4 * M, 1, TIA_NEWS, date(2023, 10, 31),
         note="seed 52.5M + series A/B 64.9M"),
    Rule("TIA", 1e9, "investor", date(2024, 11, 30), 19.86 * M, 12, TIA_DOC, date(2023, 10, 31),
         month_end=True, note="continuous linear vesting aggregated by month; derived"),
    Rule("TIA", 1e9, "team", date(2024, 11, 30), 4.92 * M, 24, TIA_DOC, date(2023, 10, 31),
         month_end=True, note="continuous linear vesting aggregated by month; derived"),
    # PYTH: 85% of 10B locked at the 2023-11-20 launch; four equal tranches of ~2.125B at 6,
    # 18, 30 and 42 months. Per tranche: ecosystem growth ~1.13B, publisher rewards ~537M,
    # the remaining ~458M private sales and protocol development (split derived).
    *[r for y in (2024, 2025, 2026, 2027) for r in (
        Rule("PYTH", 10e9, "investor", date(y, 5, 20), 250.0 * M, 1, PYTH_NEWS,
             date(2023, 11, 20), note="private sales share of the tranche; derived"),
        Rule("PYTH", 10e9, "team", date(y, 5, 20), 208.0 * M, 1, PYTH_NEWS, date(2023, 11, 20),
             note="protocol development share of the tranche; derived"),
        Rule("PYTH", 10e9, "ecosystem", date(y, 5, 20), 1667.0 * M, 1, PYTH_NEWS,
             date(2023, 11, 20), note="ecosystem growth ~1.13B + publisher rewards ~537M"),
    )],
    # ENA: core contributors 30%, investors 25% of 15B; schedules start 2024-03-05; 25% cliff
    # 2025-03-05, then 36 monthly unlocks on the 5th. The Foundation bought out early investors
    # and ended monthly investor unlocks (reported 2026-08-28).
    Rule("ENA", 15e9, "team", date(2025, 3, 5), 1125.0 * M, 1, ENA_DOC, date(2024, 4, 2)),
    Rule("ENA", 15e9, "investor", date(2025, 3, 5), 937.5 * M, 1, ENA_DOC, date(2024, 4, 2)),
    Rule("ENA", 15e9, "team", date(2025, 4, 5), 93.75 * M, 36, ENA_DOC, date(2024, 4, 2),
         note="derived: 75% of 4.5B over 36 months"),
    Rule("ENA", 15e9, "investor", date(2025, 4, 5), 78.125 * M, 17, ENA_DOC, date(2024, 4, 2),
         note="derived: 75% of 3.75B over 36 months"),
    Rule("ENA", 15e9, "investor", date(2026, 9, 5), 78.125 * M, 19, ENA_DOC, date(2024, 4, 2),
         superseded_on=date(2026, 8, 28), note=f"monthly investor unlocks ended: {ENA_BUYOUT}"),
    # STRK: early contributors 20.04%, investors 18.17% of 10B. The original plan (1.34B on
    # 2024-04-15) was replaced on 2024-02-22 by 64M/month to 2025-03-15, then 127M/month to
    # 2027-03-15; split pro rata to the two allocations.
    Rule("STRK", 10e9, "team", date(2024, 4, 15), 702.0 * M, 1, STRK_ORIG, date(2024, 2, 20),
         superseded_on=date(2024, 2, 22), note="original cliff, cancelled before it happened"),
    Rule("STRK", 10e9, "investor", date(2024, 4, 15), 638.0 * M, 1, STRK_ORIG,
         date(2024, 2, 20), superseded_on=date(2024, 2, 22),
         note="original cliff, cancelled before it happened"),
    Rule("STRK", 10e9, "team", date(2024, 4, 15), 33.6 * M, 12, STRK_NEWS, date(2024, 2, 22),
         note="64M monthly; team share pro rata"),
    Rule("STRK", 10e9, "investor", date(2024, 4, 15), 30.4 * M, 12, STRK_NEWS,
         date(2024, 2, 22), note="64M monthly; investor share pro rata"),
    Rule("STRK", 10e9, "team", date(2025, 4, 15), 66.6 * M, 24, STRK_NEWS, date(2024, 2, 22),
         note="127M monthly; team share pro rata"),
    Rule("STRK", 10e9, "investor", date(2025, 4, 15), 60.4 * M, 24, STRK_NEWS,
         date(2024, 2, 22), note="127M monthly; investor share pro rata"),
    # DYDX: ~500M for investors, founders and employees. The original 30% unlock on 2023-02-03
    # was moved on 2023-01-25 to 2023-12-01 (30%), then 40% monthly Jan-Jun 2024, 20% monthly
    # Jul 2024-Jun 2025, 10% monthly Jul 2025-Jun 2026. Investor/team split 55/45 (derived).
    Rule("DYDX", 1e9, "investor", date(2023, 2, 3), 82.5 * M, 1, DYDX_DELAY, date(2021, 9, 8),
         superseded_on=date(2023, 1, 25), note="original date, postponed"),
    Rule("DYDX", 1e9, "team", date(2023, 2, 3), 67.5 * M, 1, DYDX_DELAY, date(2021, 9, 8),
         superseded_on=date(2023, 1, 25), note="original date, postponed"),
    Rule("DYDX", 1e9, "investor", date(2023, 12, 1), 82.5 * M, 1, DYDX_DOC, date(2023, 1, 25)),
    Rule("DYDX", 1e9, "team", date(2023, 12, 1), 67.5 * M, 1, DYDX_DOC, date(2023, 1, 25)),
    Rule("DYDX", 1e9, "investor", date(2024, 1, 1), 18.33 * M, 6, DYDX_DOC, date(2023, 1, 25)),
    Rule("DYDX", 1e9, "team", date(2024, 1, 1), 15.0 * M, 6, DYDX_DOC, date(2023, 1, 25)),
    Rule("DYDX", 1e9, "investor", date(2024, 7, 1), 4.58 * M, 12, DYDX_DOC, date(2023, 1, 25)),
    Rule("DYDX", 1e9, "team", date(2024, 7, 1), 3.75 * M, 12, DYDX_DOC, date(2023, 1, 25)),
    Rule("DYDX", 1e9, "investor", date(2025, 7, 1), 2.29 * M, 12, DYDX_DOC, date(2023, 1, 25)),
    Rule("DYDX", 1e9, "team", date(2025, 7, 1), 1.875 * M, 12, DYDX_DOC, date(2023, 1, 25)),
    # APE: 15.6M on the 17th of each month after a 12-month lock (from 2023-03-17): treasury
    # 7.34M, Yuga Labs 4.17M, founders 2.22M, charity 0.28M, launch contributors ~1.6M.
    # The end date (2026-02-17, 36 months) is assumed, not confirmed.
    Rule("APE", 1e9, "team", date(2023, 3, 17), 6.39 * M, 36, APE_SPLIT, date(2022, 3, 17),
         note="Yuga Labs + founders; end date assumed"),
    Rule("APE", 1e9, "investor", date(2023, 3, 17), 1.6 * M, 36, APE_NEWS, date(2022, 3, 17),
         note="launch contributors; derived remainder; end date assumed"),
    Rule("APE", 1e9, "ecosystem", date(2023, 3, 17), 7.34 * M, 36, APE_SPLIT, date(2022, 3, 17),
         note="treasury"),
    # JUP: team cliff of ~467M on 2025-01-31, then ~39M/month (team) and ~14M/month
    # (Mercurial stakeholders) for two years; team emissions paused by the Net-Zero vote in
    # February 2026 (date approximate).
    Rule("JUP", 10e9, "team", date(2025, 1, 31), 467.0 * M, 1, JUP_TRACK, date(2024, 1, 31),
         note="team later re-locked these voluntarily for two years"),
    Rule("JUP", 10e9, "team", date(2025, 2, 28), 39.0 * M, 12, JUP_TRACK, date(2024, 1, 31),
         month_end=True, note="streamed; aggregated by month"),
    Rule("JUP", 10e9, "team", date(2026, 2, 28), 39.0 * M, 12, JUP_TRACK, date(2024, 1, 31),
         month_end=True, superseded_on=date(2026, 2, 15),
         note="paused by the Net-Zero proposal (Feb 2026; exact date approximate)"),
    Rule("JUP", 10e9, "investor", date(2025, 2, 28), 14.0 * M, 24, JUP_TRACK, date(2024, 1, 31),
         month_end=True, note="Mercurial stakeholders; streamed; aggregated by month"),
    # XRP: Ripple's escrow releases 1B XRP on the 1st of each month (most is re-escrowed).
    Rule("XRP", 100e9, "other", date(2020, 1, 1), 1000.0 * M, 84, XRP_DOC, date(2017, 12, 7),
         note="escrow release; most of each tranche is usually re-escrowed"),
]


def rows() -> list[dict]:
    out = []
    for r in RULES:
        for d in _dates(r):
            out.append({
                "token": r.token, "date": d.isoformat(), "amount": round(r.amount),
                "pct_supply": round(100.0 * r.amount / r.total_supply, 4),
                "category": r.category, "source_url": r.source_url,
                "known_since": r.known_since.isoformat() if r.known_since else "",
                "superseded_on": r.superseded_on.isoformat() if r.superseded_on else "",
                "note": r.note,
            })
    out.sort(key=lambda x: (x["token"], x["date"], x["category"], x["known_since"]))
    return out


def main() -> None:
    w = csv.DictWriter(sys.stdout, fieldnames=COLUMNS, lineterminator="\n")
    w.writeheader()
    w.writerows(rows())


if __name__ == "__main__":
    main()
