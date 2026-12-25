"""Indian cash-equity delivery costs and liquidity-bucket slippage.

Every charge is a dataclass field, so a backtest can be re-run with another broker's or a
future year's schedule. Defaults are the late-2026 schedule in docs/ARCHITECTURE.md
(Zerodha delivery, NSE):

    STT                0.1% of value on buys and sells
    NSE txn charge     0.00307% of value, both sides
    stamp duty         0.015% of value, buys only
    SEBI fee           Rs 10 per crore of value, both sides
    GST                18% on brokerage + exchange charge + SEBI fee
    DP charge          Rs 15.34 per scrip per sell day (GST included)
    brokerage          Rs 0 for delivery

A Rs 1 lakh round trip costs about 0.24% and a Rs 10,000 one about 0.38%, before slippage.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date

CRORE = 10_000_000.0
LAKH = 100_000.0


@dataclass(frozen=True)
class IndianDeliveryCosts:
    """Statutory and broker charges on one delivery fill. Implements `alphaprint.core.models.CostModel`."""

    stt_rate: float = 0.001  # both sides on delivery
    txn_charge_rate: float = 0.0000307  # NSE; BSE is about 0.0000375
    stamp_duty_rate: float = 0.00015  # buy side only
    sebi_fee_per_crore: float = 10.0
    gst_rate: float = 0.18  # on brokerage + exchange charge + SEBI fee
    dp_charge_per_sell: float = 15.34  # per scrip per sell day, GST already included
    brokerage_rate: float = 0.0  # fraction of value
    brokerage_flat: float = 0.0  # rupees per order
    brokerage_cap: float | None = None  # max brokerage per order, rupees

    def breakdown(self, side: str, quantity: float, price: float,
                  first_sell_of_day: bool = True) -> dict[str, float]:
        """Every charge for one fill, in rupees."""
        side = _side(side)
        value = abs(quantity) * price
        brokerage = value * self.brokerage_rate + (self.brokerage_flat if value > 0 else 0.0)
        if self.brokerage_cap is not None:
            brokerage = min(brokerage, self.brokerage_cap)
        stt = value * self.stt_rate
        txn = value * self.txn_charge_rate
        sebi = value * self.sebi_fee_per_crore / CRORE
        stamp = value * self.stamp_duty_rate if side == "buy" else 0.0
        gst = (brokerage + txn + sebi) * self.gst_rate
        dp = self.dp_charge_per_sell if (side == "sell" and first_sell_of_day and value > 0) else 0.0
        parts = {"brokerage": brokerage, "stt": stt, "txn_charge": txn, "sebi_fee": sebi,
                 "stamp_duty": stamp, "gst": gst, "dp_charge": dp}
        parts["total"] = sum(parts.values())
        return parts

    def fill_cost(self, side: str, quantity: float, price: float, trade_date: date | None = None,
                  first_sell_of_day: bool = True) -> float:
        """Total charges for one fill. The engine sends one sell per scrip per day, so the DP
        charge is applied once per scrip per sell day."""
        return self.breakdown(side, quantity, price, first_sell_of_day)["total"]

    def round_trip_pct(self, value: float) -> float:
        """Buy then sell `value` rupees at an unchanged price; total charges as % of value."""
        cost = self.fill_cost("buy", value, 1.0) + self.fill_cost("sell", value, 1.0)
        return 100.0 * cost / value

    def params(self) -> dict[str, float | None]:
        return asdict(self)


# Median daily traded value (rupees) lower bounds and one-way slippage in basis points.
# Calibrated for Indian cash equities: a large cap's half spread plus market impact at a
# small order is a few bps; an illiquid small cap's is closer to 1%.
DEFAULT_BUCKETS: tuple[tuple[float, float], ...] = (
    (100 * CRORE, 5.0),   # >= Rs 100 cr a day
    (20 * CRORE, 10.0),   # Rs 20-100 cr
    (5 * CRORE, 20.0),    # Rs 5-20 cr
    (1 * CRORE, 40.0),    # Rs 1-5 cr
    (25 * LAKH, 75.0),    # Rs 25 lakh - 1 cr
    (0.0, 150.0),         # below Rs 25 lakh
)


@dataclass(frozen=True)
class LiquiditySlippage:
    """One-way slippage from the stock's trailing median daily traded value.

    slippage_bps = bucket_bps(median value) + impact_bps * sqrt(order value / median value)

    The bucket term is the half spread and base impact; the square-root term charges extra
    when an order is a large share of a day's trading. Buys fill above the open by the
    slippage, sells below it. Unknown liquidity falls in the worst bucket.
    """

    buckets: tuple[tuple[float, float], ...] = field(default=DEFAULT_BUCKETS)
    impact_bps: float = 100.0  # at 1% participation adds 10 bps, at 4% adds 20 bps

    def bucket(self, median_value: float | None) -> int:
        if median_value is None or not math.isfinite(median_value) or median_value <= 0:
            return len(self.buckets) - 1
        for i, (floor, _) in enumerate(self.buckets):
            if median_value >= floor:
                return i
        return len(self.buckets) - 1

    def slippage_bps(self, median_value: float | None, order_value: float = 0.0) -> float:
        base = self.buckets[self.bucket(median_value)][1]
        if median_value and median_value > 0 and order_value > 0:
            return base + self.impact_bps * math.sqrt(order_value / median_value)
        return base

    def fill_price(self, side: str, ref_price: float, median_value: float | None,
                   order_value: float = 0.0) -> float:
        frac = self.slippage_bps(median_value, order_value) / 10_000.0
        return ref_price * (1 + frac) if _side(side) == "buy" else ref_price * (1 - frac)


@dataclass(frozen=True)
class NoSlippage:
    def slippage_bps(self, median_value: float | None, order_value: float = 0.0) -> float:
        return 0.0

    def fill_price(self, side: str, ref_price: float, median_value: float | None,
                   order_value: float = 0.0) -> float:
        return ref_price


def _side(side: str) -> str:
    s = side.lower()
    if s not in ("buy", "sell"):
        raise ValueError(f"side must be 'buy' or 'sell', got {side!r}")
    return s
