"""The crypto universe: a BTC/ETH core and about 30 large altcoins, all as Binance USDT pairs.

The list is fixed by hand in late 2026, so it carries survivorship bias. To soften it, it keeps
names that died or migrated (LUNA collapsed in May 2022, FTT in November 2022, MATIC migrated to
POL in September 2024): the backtest sees them fall and liquidates them when their data ends.
"""

from __future__ import annotations

QUOTE = "USDT"

CORE: tuple[str, ...] = ("BTC", "ETH")

# Large caps with 2020-21 history, then newer tokens with heavy team/investor vesting
# (the ones the unlock calendar matters for), then dead or migrated names.
ALTS: tuple[str, ...] = (
    "BNB", "XRP", "ADA", "SOL", "DOGE", "DOT", "AVAX", "LINK", "LTC", "TRX", "ATOM", "NEAR",
    "UNI", "FIL", "AAVE", "ICP",
    "APT", "ARB", "OP", "SUI", "SEI", "TIA", "STRK", "IMX", "DYDX", "APE", "AXS", "SAND",
    "WLD", "JUP", "PYTH", "ENA",
    "LUNA", "FTT", "MATIC",
)

# Futures history (funding, premium index, quarterly basis, open interest) is collected for
# these by default: the S8 throttle is market-wide and reads BTC and ETH only.
FUTURES_DEFAULT: tuple[str, ...] = ("BTC", "ETH")

# Deribit lists options (and DVOL) only for these.
OPTIONS_CURRENCIES: tuple[str, ...] = ("BTC", "ETH")

# Symbols whose Binance ticker was reused for a different asset after a gap. The loader
# splits a series at any gap longer than this many days and treats the later part as new.
SPLIT_GAP_DAYS = 7


def spot_symbol(asset: str) -> str:
    return f"{asset.upper()}{QUOTE}"


def asset_of(symbol: str) -> str:
    s = symbol.upper().split("_")[0]
    return s.removesuffix(QUOTE)


def all_assets() -> tuple[str, ...]:
    return CORE + ALTS
