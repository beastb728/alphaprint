"""Capital-gains tax on listed Indian equity (STT paid), computed per financial year.

Rules implemented (Income-tax Act sections 111A, 112A, 70, 72, 74):

- A share held more than 12 months is long-term, otherwise short-term.
- Short-term gains are taxed at 20%; long-term gains at 12.5% on the part of the year's total
  above Rs 1.25 lakh. Health and education cess (4%) is added on top; set `cess_rate=0` to get
  the bare rates.
- Within a year, short-term losses offset short-term gains first, then long-term gains.
  Long-term losses offset only long-term gains.
- Net losses carry forward for 8 years. Brought-forward short-term losses offset short-term
  then long-term gains; brought-forward long-term losses offset only long-term gains. The
  oldest losses are used first.
- The gain is sale value less cost of acquisition and transfer expenses. STT is not deductible
  (section 48), so each realised trade should carry `taxable_gain` (gain with every charge
  except STT deducted); `pnl` is used when it is missing.

Rates are a schedule of regimes keyed by transfer date. The default applies today's rates
(from 23 July 2024) to every year, which is what the strategy would pay going forward. Pass
`regimes=HISTORICAL_REGIMES` to apply the 15% / 10%-above-Rs 1 lakh rates that held before.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

import pandas as pd
from dateutil.relativedelta import relativedelta


@dataclass(frozen=True)
class TaxRegime:
    effective_from: date  # applies to transfers on or after this date
    stcg_rate: float
    ltcg_rate: float
    ltcg_exemption: float  # per financial year; the regime in force on 31 March decides


CURRENT_REGIME = TaxRegime(date(2024, 7, 23), stcg_rate=0.20, ltcg_rate=0.125,
                           ltcg_exemption=125_000.0)
HISTORICAL_REGIMES: tuple[TaxRegime, ...] = (
    TaxRegime(date(2018, 4, 1), stcg_rate=0.15, ltcg_rate=0.10, ltcg_exemption=100_000.0),
    CURRENT_REGIME,
)


def financial_year(d: date) -> int:
    """Starting calendar year of the Indian financial year (April-March): 2026-03-31 -> 2025."""
    d = pd.Timestamp(d).date()
    return d.year if d.month >= 4 else d.year - 1


def fy_label(fy: int) -> str:
    return f"FY{fy}-{(fy + 1) % 100:02d}"


def fy_end(fy: int) -> date:
    return date(fy + 1, 3, 31)


def is_long_term(buy_date: date, sell_date: date, months: int = 12) -> bool:
    """Held more than `months` months: bought 2025-01-10, sold 2026-01-10 is short-term;
    sold 2026-01-11 is long-term."""
    buy_date, sell_date = pd.Timestamp(buy_date).date(), pd.Timestamp(sell_date).date()
    return sell_date > buy_date + relativedelta(months=months)


@dataclass
class FYTax:
    fy: int
    st_gains: float = 0.0
    st_losses: float = 0.0
    lt_gains: float = 0.0
    lt_losses: float = 0.0
    taxable_st: float = 0.0
    taxable_lt: float = 0.0  # after set-off and exemption
    exemption_used: float = 0.0
    tax_before_cess: float = 0.0
    cess: float = 0.0
    tax: float = 0.0
    st_loss_carried: list[tuple[int, float]] = field(default_factory=list)  # (origin fy, amount)
    lt_loss_carried: list[tuple[int, float]] = field(default_factory=list)

    @property
    def label(self) -> str:
        return fy_label(self.fy)

    def as_dict(self) -> dict[str, Any]:
        return {
            "fy": self.label, "st_gains": self.st_gains, "st_losses": self.st_losses,
            "lt_gains": self.lt_gains, "lt_losses": self.lt_losses,
            "taxable_st": self.taxable_st, "taxable_lt": self.taxable_lt,
            "exemption_used": self.exemption_used, "tax": self.tax,
            "st_loss_carried": sum(a for _, a in self.st_loss_carried),
            "lt_loss_carried": sum(a for _, a in self.lt_loss_carried),
        }


@dataclass(frozen=True)
class IndianEquityTax:
    """Implements `alphaprint.core.models.TaxModel` (tax for one financial year) and computes a
    multi-year schedule with loss carry-forward (`by_financial_year`)."""

    regimes: Sequence[TaxRegime] = (CURRENT_REGIME,)
    cess_rate: float = 0.04
    long_term_months: int = 12
    carry_forward_years: int = 8

    def regime_on(self, d: date) -> TaxRegime:
        ordered = sorted(self.regimes, key=lambda r: r.effective_from)
        chosen = ordered[0]
        for r in ordered:
            if d >= r.effective_from:
                chosen = r
        return chosen

    # -- protocol ----------------------------------------------------------------------------
    def tax_due(self, realised: list[dict[str, Any]]) -> float:
        """Tax on trades realised in one financial year, ignoring losses from earlier years."""
        years = {financial_year(_sell_date(t)) for t in realised}
        if len(years) > 1:
            raise ValueError(f"tax_due takes one financial year, got {sorted(years)}; "
                             "use by_financial_year")
        if not years:
            return 0.0
        return self.compute_year(years.pop(), realised).tax

    # -- full schedule -----------------------------------------------------------------------
    def by_financial_year(self, realised: Iterable[dict[str, Any]],
                          st_carry: list[tuple[int, float]] | None = None,
                          lt_carry: list[tuple[int, float]] | None = None) -> list[FYTax]:
        groups: dict[int, list[dict[str, Any]]] = {}
        for t in realised:
            groups.setdefault(financial_year(_sell_date(t)), []).append(t)
        out: list[FYTax] = []
        st_cf, lt_cf = list(st_carry or []), list(lt_carry or [])
        for fy in range(min(groups), max(groups) + 1) if groups else []:
            res = self.compute_year(fy, groups.get(fy, []), st_cf, lt_cf)
            st_cf, lt_cf = res.st_loss_carried, res.lt_loss_carried
            out.append(res)
        return out

    def compute_year(self, fy: int, trades: Iterable[dict[str, Any]],
                     st_carry: list[tuple[int, float]] | None = None,
                     lt_carry: list[tuple[int, float]] | None = None) -> FYTax:
        res = FYTax(fy=fy)
        st_gain: dict[float, float] = {}  # rate -> positive gains
        lt_gain: dict[float, float] = {}
        st_loss = lt_loss = 0.0
        for t in trades:
            sell = _sell_date(t)
            if financial_year(sell) != fy:
                raise ValueError(f"trade sold {sell} is not in {fy_label(fy)}")
            gain = float(t.get("taxable_gain", t.get("pnl", 0.0)))
            regime = self.regime_on(sell)
            if is_long_term(_buy_date(t), sell, self.long_term_months):
                if gain >= 0:
                    lt_gain[regime.ltcg_rate] = lt_gain.get(regime.ltcg_rate, 0.0) + gain
                else:
                    lt_loss -= gain
            else:
                if gain >= 0:
                    st_gain[regime.stcg_rate] = st_gain.get(regime.stcg_rate, 0.0) + gain
                else:
                    st_loss -= gain
        res.st_gains, res.lt_gains = sum(st_gain.values()), sum(lt_gain.values())
        res.st_losses, res.lt_losses = st_loss, lt_loss

        # Current-year set-off: ST loss -> ST gains, then LT gains; LT loss -> LT gains.
        st_loss = _absorb(st_gain, st_loss)
        st_loss = _absorb(lt_gain, st_loss)
        lt_loss = _absorb(lt_gain, lt_loss)

        # Brought-forward losses, oldest first, dropping any older than the carry window.
        min_fy = fy - self.carry_forward_years
        st_cf = [(o, a) for o, a in sorted(st_carry or []) if o >= min_fy and a > 0]
        lt_cf = [(o, a) for o, a in sorted(lt_carry or []) if o >= min_fy and a > 0]
        new_st_cf = []
        for origin, amount in st_cf:
            amount = _absorb(st_gain, amount)
            amount = _absorb(lt_gain, amount)
            if amount > 1e-9:
                new_st_cf.append((origin, amount))
        new_lt_cf = []
        for origin, amount in lt_cf:
            amount = _absorb(lt_gain, amount)
            if amount > 1e-9:
                new_lt_cf.append((origin, amount))
        if st_loss > 1e-9:
            new_st_cf.append((fy, st_loss))
        if lt_loss > 1e-9:
            new_lt_cf.append((fy, lt_loss))
        res.st_loss_carried, res.lt_loss_carried = new_st_cf, new_lt_cf

        # Long-term exemption on the year's remaining LT gains, highest rate first.
        exemption = self.regime_on(fy_end(fy)).ltcg_exemption
        before = sum(lt_gain.values())
        _absorb(lt_gain, exemption)
        res.exemption_used = before - sum(lt_gain.values())

        res.taxable_st = sum(st_gain.values())
        res.taxable_lt = sum(lt_gain.values())
        res.tax_before_cess = (sum(r * a for r, a in st_gain.items())
                               + sum(r * a for r, a in lt_gain.items()))
        res.cess = res.tax_before_cess * self.cess_rate
        res.tax = res.tax_before_cess + res.cess
        return res


def _absorb(gains: dict[float, float], loss: float) -> float:
    """Use `loss` against `gains` (rate -> amount), highest rate first. Returns unused loss."""
    for rate in sorted(gains, reverse=True):
        if loss <= 0:
            break
        used = min(gains[rate], loss)
        gains[rate] -= used
        loss -= used
    return max(loss, 0.0)


def _sell_date(t: dict[str, Any]) -> date:
    return pd.Timestamp(t["sell_date"]).date()


def _buy_date(t: dict[str, Any]) -> date:
    return pd.Timestamp(t["buy_date"]).date()
