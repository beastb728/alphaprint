"""Fees and slippage for intraday fills (RULES.md section 0.3).

India: NSE intraday (MIS) at a Zerodha-style late-2026 schedule. A Rs 25,000 round trip costs
about Rs 26.5 (0.11%) before slippage.
Crypto: a flat fee per side (Binance taker 0.10% base case, 0.30% stress case for an Indian
exchange with GST) plus a funding charge on positions open across the 16:00 UTC settlement.
"""

from __future__ import annotations

from dataclasses import dataclass

CRORE = 10_000_000.0


@dataclass(frozen=True)
class IndiaIntradayCosts:
    brokerage_rate: float = 0.0003
    brokerage_cap: float = 20.0  # rupees per order
    stt_sell_rate: float = 0.00025
    txn_rate: float = 0.0000297
    stamp_buy_rate: float = 0.00003
    sebi_per_crore: float = 10.0
    gst_rate: float = 0.18

    def order(self, side: str, value: float) -> float:
        """Charges on one order of `value` rupees; side is 'buy' or 'sell'."""
        value = abs(value)
        if value == 0:
            return 0.0
        brokerage = min(value * self.brokerage_rate, self.brokerage_cap)
        txn = value * self.txn_rate
        sebi = value * self.sebi_per_crore / CRORE
        stt = value * self.stt_sell_rate if side == "sell" else 0.0
        stamp = value * self.stamp_buy_rate if side == "buy" else 0.0
        gst = (brokerage + txn + sebi) * self.gst_rate
        return brokerage + txn + sebi + stt + stamp + gst

    def round_trip(self, side: int, entry_value: float, exit_value: float,
                   crosses_funding: bool = False) -> float:
        """side +1 long (buy then sell), -1 short (sell then buy)."""
        if side > 0:
            return self.order("buy", entry_value) + self.order("sell", exit_value)
        return self.order("sell", entry_value) + self.order("buy", exit_value)


@dataclass(frozen=True)
class CryptoCosts:
    fee_rate: float = 0.001  # per side
    funding_rate: float = 0.0001  # charged once if the position spans 16:00 UTC

    def round_trip(self, side: int, entry_value: float, exit_value: float,
                   crosses_funding: bool = False) -> float:
        fees = (abs(entry_value) + abs(exit_value)) * self.fee_rate
        return fees + (abs(entry_value) * self.funding_rate if crosses_funding else 0.0)


CRYPTO_STRESS = CryptoCosts(fee_rate=0.003)


@dataclass(frozen=True)
class Slippage:
    """One-way slippage in basis points by kind of fill. Entries, targets and time exits use
    `normal`; stop exits use `stop` (stops fill in a rush)."""

    normal_bps: float
    stop_bps: float

    def frac(self, kind: str) -> float:
        return (self.stop_bps if kind == "stop" else self.normal_bps) / 10_000.0


INDIA_SLIP = Slippage(5.0, 10.0)
CRYPTO_MAJOR_SLIP = Slippage(2.0, 5.0)
CRYPTO_OTHER_SLIP = Slippage(5.0, 10.0)
CRYPTO_TAX = 0.30  # on each profitable trade, no set-off of losses


def slippage_for(market: str, symbol: str) -> Slippage:
    from alphaprint.intraday.config import CRYPTO_MAJORS

    if market == "india":
        return INDIA_SLIP
    return CRYPTO_MAJOR_SLIP if symbol in CRYPTO_MAJORS else CRYPTO_OTHER_SLIP
