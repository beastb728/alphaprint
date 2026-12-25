"""Long-only cash-account portfolio engine driven by `SignalOutput`s.

Timing (the point-in-time contract): a signal public at `as_of` acts at `Store.next_open(as_of)`,
at that day's open price, moved against us by slippage. Each trading day runs in this order:

1. Corporate actions: share counts follow split and bonus ex-dates (unadjusted prices plus an
   explicit share adjustment); cash dividends are credited net of tax on the ex-date.
2. Sells at the open: positions whose `hold_days` are up, positions with an exit signal due
   today, and positions in a stock under an active veto. A stock with no bar today cannot be
   sold; the exit waits for its next bar and is flagged.
3. Throttle: if gross exposure is above the allowed fraction of equity (plus a tolerance), all
   tradable positions are trimmed pro rata.
4. Buys at the open: entry signals due today that are not vetoed and not already held, ranked
   by strength. Each gets an equal slot of equity x throttle / max_positions, capped by
   `max_weight` of equity, by `adv_cap` of the stock's trailing median daily traded value, by
   the room left under the throttle and by cash.
5. Close: positions are marked at the close. A stock with no bar keeps its last price and is
   flagged as stale (suspended or delisted).
6. On the last trading day of each financial year the year's capital-gains tax is computed with
   loss carry-forward and paid from cash.

The same `Simulator` runs the backtest (`run_backtest`) and the paper ledger (`paper.py`), which
saves and reloads its `Book` between steps.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

import pandas as pd

from alphaprint.backtest.costs import IndianDeliveryCosts, LiquiditySlippage
from alphaprint.backtest.data import Calendar, PricePanel, normalise_signals, str_or_none
from alphaprint.backtest.tax import IndianEquityTax, financial_year, fy_label
from alphaprint.core.models import SignalOutput
from alphaprint.core.store import Store


@dataclass
class BacktestConfig:
    initial_capital: float = 1_000_000.0
    max_positions: int = 20
    max_weight: float = 0.10  # of equity per stock
    adv_cap: float = 0.02  # order value as a fraction of trailing median daily traded value
    adv_window: int = 60  # bars in the trailing median
    adv_min_bars: int = 10  # fewer bars of history -> no entry
    default_hold_days: int = 40  # trading days, when a signal gives none
    default_veto_days: int = 20  # trading days, when a veto or throttle has no expiry
    min_trade_value: float = 5_000.0  # rupees; smaller entries are skipped
    throttle_tolerance: float = 0.05  # trim only when gross exceeds the cap by this fraction
    liquidate_at_end: bool = True  # sell everything at the last close of a backtest
    pay_tax: bool = True  # pay each financial year's tax from the account
    dividend_tax_rate: float = 0.312  # dividends are taxed at the slab rate (30% + 4% cess)
    suspicious_move: float = 0.5  # flag a held stock's close-to-close move larger than this
    exchange: str = "NSE"
    series: tuple[str, ...] | None = None  # None: any series, the most traded one per day
    cost_model: Any = field(default_factory=IndianDeliveryCosts)
    slippage: Any = field(default_factory=LiquiditySlippage)
    tax_model: Any = field(default_factory=IndianEquityTax)

    def describe(self) -> dict[str, Any]:
        out = {k: v for k, v in asdict(self).items()
               if k not in ("cost_model", "slippage", "tax_model")}
        for name in ("cost_model", "slippage", "tax_model"):
            obj = getattr(self, name)
            out[name] = type(obj).__name__
        return out


# -- state -------------------------------------------------------------------------------------

@dataclass
class Position:
    key: str
    isin: str | None
    symbol: str | None
    quantity: float
    cost_basis: float  # rupees paid incl. buy charges, for the shares still held
    taxable_basis: float  # cost basis without STT (not deductible for capital gains)
    entry_date: date
    entry_price: float
    exit_due: date
    hold_days: int
    signal_code: str
    strength: float
    reason: str
    event_ids: list[str]
    last_price: float
    last_mark: date
    dividends: float = 0.0  # net dividends received on the shares still held
    stale_since: date | None = None  # first day without a bar in the current gap
    exit_reason: str | None = None  # set when an exit is waiting for a bar


@dataclass
class Order:
    """A pending action from an entry or exit signal, due at the open of `fill_date`."""

    order_id: int
    kind: str  # "entry" or "exit"
    key: str | None  # None: market-wide exit
    isin: str | None
    symbol: str | None
    fill_date: date
    signal_code: str
    strength: float
    hold_days: int
    as_of: str
    reason: str
    event_ids: list[str]


@dataclass
class Window:
    """An active veto or throttle: applies to opens on days start <= d < end."""

    kind: str  # "veto" or "throttle"
    key: str | None  # None: market-wide
    start: date
    end: date
    strength: float
    signal_code: str
    reason: str


@dataclass
class Book:
    cash: float
    initial_capital: float
    positions: dict[str, Position] = field(default_factory=dict)
    pending: list[Order] = field(default_factory=list)
    windows: list[Window] = field(default_factory=list)
    trades: list[dict[str, Any]] = field(default_factory=list)
    fills: list[dict[str, Any]] = field(default_factory=list)
    equity: list[dict[str, Any]] = field(default_factory=list)
    flags: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    taxes: list[dict[str, Any]] = field(default_factory=list)
    st_carry: list[tuple[int, float]] = field(default_factory=list)
    lt_carry: list[tuple[int, float]] = field(default_factory=list)
    settled_fys: list[int] = field(default_factory=list)
    last_day: date | None = None
    next_id: int = 1
    cum_costs: float = 0.0
    cum_slippage: float = 0.0
    cum_tax: float = 0.0
    cum_dividends: float = 0.0

    # -- (de)serialisation for the paper ledger ----------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["positions"] = {k: asdict(p) for k, p in self.positions.items()}
        return _jsonable(d)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Book:
        d = dict(d)
        positions = {k: Position(**_dates(p, ("entry_date", "exit_due", "last_mark",
                                                  "stale_since")))
                     for k, p in d.pop("positions").items()}
        pending = [Order(**_dates(o, ("fill_date",))) for o in d.pop("pending")]
        windows = [Window(**_dates(w, ("start", "end"))) for w in d.pop("windows")]
        last_day = d.pop("last_day")
        book = cls(positions=positions, pending=pending, windows=windows, **d)
        book.last_day = pd.Timestamp(last_day).date() if last_day else None
        book.st_carry = [tuple(x) for x in book.st_carry]
        book.lt_carry = [tuple(x) for x in book.lt_carry]
        return book


def _jsonable(o: Any) -> Any:
    if isinstance(o, dict):
        return {k: _jsonable(v) for k, v in o.items()}
    if isinstance(o, list | tuple):
        return [_jsonable(v) for v in o]
    if isinstance(o, date):
        return o.isoformat()
    if isinstance(o, float) and not math.isfinite(o):
        return None
    if hasattr(o, "item"):
        return o.item()
    return o


def _dates(d: dict[str, Any], keys: Iterable[str]) -> dict[str, Any]:
    d = dict(d)
    for k in keys:
        if d.get(k):
            d[k] = pd.Timestamp(d[k]).date()
    return d


# -- simulator ---------------------------------------------------------------------------------

class Simulator:
    def __init__(self, config: BacktestConfig, calendar: Calendar, panel: PricePanel,
                 book: Book | None = None):
        self.cfg = config
        self.cal = calendar
        self.panel = panel
        self.book = book or Book(cash=config.initial_capital,
                                 initial_capital=config.initial_capital)

    # -- signals -----------------------------------------------------------------------------
    def ingest(self, signals: pd.DataFrame) -> int:
        """Turn signal rows into pending orders and veto/throttle windows. The ones created
        by this call are kept in `self.created` for the paper ledger."""
        b, n = self.book, 0
        self.created: list[Order | Window] = []
        for s in signals.itertuples(index=False):
            isin, symbol = str_or_none(s.isin), str_or_none(s.symbol)
            key = self.panel.resolve_key(isin, symbol) if (isin or symbol) else None
            fill = self.cal.fill_date(s.as_of)
            kind = s.kind
            if kind in ("long_entry", "exit"):
                if kind == "long_entry" and key is None:
                    continue
                hold = s.hold_days
                hold = int(hold) if hold is not None and not pd.isna(hold) else None
                b.pending.append(Order(
                    order_id=b.next_id, kind="entry" if kind == "long_entry" else "exit",
                    key=key, isin=isin, symbol=symbol, fill_date=fill,
                    signal_code=s.signal_code, strength=float(s.strength),
                    hold_days=max(1, hold or self.cfg.default_hold_days),
                    as_of=pd.Timestamp(s.as_of).isoformat(), reason=str(s.reason or ""),
                    event_ids=list(s.event_ids or [])))
                self.created.append(b.pending[-1])
                b.next_id += 1
            elif kind in ("veto", "throttle"):
                exp = s.expires_at
                if exp is not None and not pd.isna(exp):
                    end = self.cal.first_open_at_or_after(exp)
                else:
                    end = self.cal.offset(fill, self.cfg.default_veto_days)
                if end <= fill:
                    continue
                strength = min(max(float(s.strength), 0.0), 1.0) if kind == "throttle" else 0.0
                b.windows.append(Window(kind=kind, key=key, start=fill, end=end,
                                        strength=strength, signal_code=s.signal_code,
                                        reason=str(s.reason or "")))
                self.created.append(b.windows[-1])
            else:
                continue
            n += 1
        b.pending.sort(key=lambda o: (o.fill_date, o.order_id))
        return n

    # -- one trading day ---------------------------------------------------------------------
    def process_day(self, day: date) -> None:
        b, p = self.book, self.panel
        sold_today: set[str] = set()

        # 1. Corporate actions before the open.
        for pos in list(b.positions.values()):
            if p.has_bar(pos.key, day):
                step = p.step_on(pos.key, day)
                if abs(step - 1.0) > 1e-12 and step > 0:
                    pos.quantity /= step
                    pos.last_price *= step
                    self._flag(day, pos, "corporate_action",
                               f"share count x{1 / step:.4g} on ex-date")
            div = sum(p.dividends.get((pos.key, d), 0.0) for d in self._days_since_last(day))
            if div:
                net = pos.quantity * div * (1 - self.cfg.dividend_tax_rate)
                b.cash += net
                b.cum_dividends += net
                pos.dividends += net

        vetoed, market_veto = self._active_vetoes(day)
        g, stock_throttle = self._throttle(day)

        # 2. Sells at the open.
        due = [o for o in b.pending if o.fill_date <= day]
        b.pending = [o for o in b.pending if o.fill_date > day]
        exit_orders = [o for o in due if o.kind == "exit"]
        entry_orders = [o for o in due if o.kind == "entry"]
        exit_keys: dict[str, str] = {}
        market_exit = None
        for o in exit_orders:
            if o.key is None:
                market_exit = o
            else:
                exit_keys.setdefault(o.key, o.signal_code)
        for key, pos in list(b.positions.items()):
            reason = pos.exit_reason
            if market_exit is not None:
                reason = reason or f"exit_signal:{market_exit.signal_code}"
            if key in exit_keys:
                reason = reason or f"exit_signal:{exit_keys[key]}"
            if market_veto or key in vetoed:
                reason = reason or "veto"
            if pos.exit_due <= day:
                reason = reason or "hold_days"
            if reason is None:
                continue
            px = p.open_on(key, day)
            if px is None:
                if pos.exit_reason is None:
                    self._flag(day, pos, "exit_deferred_no_price", reason)
                pos.exit_reason = reason
                continue
            self._sell(pos, pos.quantity, day, px, reason, first_today=key not in sold_today)
            sold_today.add(key)

        # 3. Throttle trim.
        equity_open, gross_open = self._value_at_open(day)
        cap = g * equity_open
        if gross_open > cap * (1 + self.cfg.throttle_tolerance) and gross_open > 0:
            keep = cap / gross_open
            for key, pos in list(b.positions.items()):
                px = p.open_on(key, day)
                if px is None:
                    continue
                qty = math.floor(pos.quantity * (1 - keep))
                if qty > 0:
                    self._sell(pos, qty, day, px, "throttle", first_today=key not in sold_today)
                    sold_today.add(key)
            equity_open, gross_open = self._value_at_open(day)

        # 4. Buys at the open.
        entry_orders.sort(key=lambda o: (-o.strength, o.as_of, o.signal_code, o.key or ""))
        seen: set[str] = set()
        for o in entry_orders:
            key = o.key
            skip = None
            if key in seen:
                skip = "duplicate_same_day"
            elif key in b.positions:
                skip = "already_held"
            elif market_veto or key in vetoed:
                skip = "vetoed"
            elif key in exit_keys or market_exit is not None:
                skip = "exit_signal_same_day"
            elif len(b.positions) >= self.cfg.max_positions:
                skip = "max_positions"
            elif not p.has_bar(key, day):
                skip = "no_price_on_fill_day"
            seen.add(key)
            if skip:
                self._skip(day, o, skip)
                continue
            filled = self._buy(o, day, equity_open, gross_open, g * stock_throttle.get(key, 1.0),
                               g)
            if filled:
                equity_open, gross_open = self._value_at_open(day)

        # 5. Close: mark to market.
        self._mark(day)

        # 6. Financial-year tax.
        if financial_year(self.cal.next_day_after(day)) != financial_year(day):
            self.settle_tax(financial_year(day), day)
            if b.equity and b.equity[-1]["date"] == day:
                self._update_equity_row(day)

        b.windows = [w for w in b.windows if w.end > day]
        b.last_day = day

    def _days_since_last(self, day: date) -> list[date]:
        """Calendar dates after the previous processed day up to `day` (so an ex-date on a
        holiday is not missed)."""
        last = self.book.last_day
        if last is None or last >= day:
            return [day]
        n = (day - last).days
        return [last + timedelta(days=k) for k in range(1, n + 1)]

    # -- actions -----------------------------------------------------------------------------
    def _buy(self, o: Order, day: date, equity_open: float, gross_open: float,
             slot_scale: float, g: float) -> bool:
        b, p, cfg = self.book, self.panel, self.cfg
        key = o.key
        med = p.median_value(key, day)
        if med is None:
            self._skip(day, o, "no_liquidity_history")
            return False
        open_px = p.open_on(key, day)
        target = min(equity_open * slot_scale / cfg.max_positions,
                     equity_open * cfg.max_weight,
                     cfg.adv_cap * med,
                     max(g * equity_open - gross_open, 0.0))
        fill_px = cfg.slippage.fill_price("buy", open_px, med, target)
        qty = math.floor(target / fill_px) if fill_px > 0 else 0
        cost = cfg.cost_model.fill_cost("buy", qty, fill_px, day) if qty else 0.0
        while qty > 0 and qty * fill_px + cost > b.cash:
            qty = min(qty - 1, math.floor(qty * b.cash / (qty * fill_px + cost)))
            cost = cfg.cost_model.fill_cost("buy", qty, fill_px, day) if qty > 0 else 0.0
        if qty <= 0 or qty * fill_px < cfg.min_trade_value:
            limit = "cash" if target >= cfg.min_trade_value else _binding_limit(
                equity_open, slot_scale, cfg, med, g, gross_open)
            self._skip(day, o, f"too_small:{limit}")
            return False
        value = qty * fill_px
        stt = _stt_part(cfg.cost_model, "buy", qty, fill_px)
        slip = qty * (fill_px - open_px)
        b.cash -= value + cost
        b.cum_costs += cost
        b.cum_slippage += slip
        pos = Position(
            key=key, isin=o.isin, symbol=o.symbol or p.symbols.get(key), quantity=float(qty),
            cost_basis=value + cost, taxable_basis=value + cost - stt, entry_date=day,
            entry_price=fill_px, exit_due=self.cal.offset(day, o.hold_days),
            hold_days=o.hold_days, signal_code=o.signal_code, strength=o.strength,
            reason=o.reason, event_ids=o.event_ids, last_price=open_px, last_mark=day)
        b.positions[key] = pos
        b.fills.append({"date": day, "key": key, "symbol": pos.symbol, "side": "buy",
                        "quantity": float(qty), "ref_price": open_px, "price": fill_px,
                        "value": value, "costs": cost, "slippage": slip, "reason": "entry",
                        "signal_code": o.signal_code, "as_of": o.as_of})
        return True

    def _sell(self, pos: Position, qty: float, day: date, ref_px: float, reason: str,
              first_today: bool = True) -> None:
        b, cfg = self.book, self.cfg
        qty = min(qty, pos.quantity)
        frac = qty / pos.quantity
        med = self.panel.median_value(pos.key, day)
        fill_px = cfg.slippage.fill_price("sell", ref_px, med, qty * ref_px)
        value = qty * fill_px
        cost = _fill_cost(cfg.cost_model, "sell", qty, fill_px, day, first_today)
        stt = _stt_part(cfg.cost_model, "sell", qty, fill_px)
        slip = qty * (ref_px - fill_px)
        basis = pos.cost_basis * frac
        tax_basis = pos.taxable_basis * frac
        divs = pos.dividends * frac
        proceeds = value - cost
        pnl = proceeds - basis + divs
        b.cash += proceeds
        b.cum_costs += cost
        b.cum_slippage += slip
        b.fills.append({"date": day, "key": pos.key, "symbol": pos.symbol, "side": "sell",
                        "quantity": qty, "ref_price": ref_px, "price": fill_px, "value": value,
                        "costs": cost, "slippage": slip, "reason": reason,
                        "signal_code": pos.signal_code, "as_of": None})
        b.trades.append({
            "key": pos.key, "isin": pos.isin, "symbol": pos.symbol,
            "signal_code": pos.signal_code, "strength": pos.strength,
            "entry_date": pos.entry_date, "exit_date": day, "buy_date": pos.entry_date,
            "sell_date": day, "quantity": qty, "entry_price": pos.entry_price,
            "exit_price": fill_px, "buy_cost": basis, "sell_proceeds": proceeds,
            "dividends": divs, "pnl": pnl, "return": pnl / basis if basis else 0.0,
            "taxable_gain": (value - (cost - stt)) - tax_basis,
            "holding_days": self.cal.count_between(pos.entry_date, day),
            "exit_reason": reason, "partial": frac < 1 - 1e-12,
            "stale_exit": pos.stale_since is not None, "event_ids": list(pos.event_ids),
        })
        pos.quantity -= qty
        pos.cost_basis -= basis
        pos.taxable_basis -= tax_basis
        pos.dividends -= divs
        if pos.quantity <= 1e-9:
            del b.positions[pos.key]

    def _mark(self, day: date) -> None:
        b, p = self.book, self.panel
        for pos in b.positions.values():
            px = p.close_on(pos.key, day)
            if px is None:
                if pos.stale_since is None:
                    pos.stale_since = day
                    self._flag(day, pos, "stale_price",
                               f"no bar; marked at last close {pos.last_price:.2f} "
                               f"from {pos.last_mark}")
                continue
            if pos.last_mark < day and pos.last_price > 0:
                move = px / pos.last_price - 1
                if abs(move) > self.cfg.suspicious_move:
                    self._flag(day, pos, "suspicious_move",
                               f"{move:+.0%} close-to-close; check corporate actions")
            if pos.stale_since is not None:
                self._flag(day, pos, "stale_resolved", f"bar again after {pos.stale_since}")
                pos.stale_since = None
            pos.last_price, pos.last_mark = px, day
        self._append_equity_row(day)

    def _equity_values(self) -> tuple[float, float, int]:
        b = self.book
        gross = sum(pos.quantity * pos.last_price for pos in b.positions.values())
        stale = sum(1 for pos in b.positions.values() if pos.stale_since is not None)
        return gross, b.cash + gross, stale

    def _append_equity_row(self, day: date) -> None:
        b = self.book
        gross, equity, stale = self._equity_values()
        g, _ = self._throttle(day)
        b.equity.append({"date": day, "cash": b.cash, "gross": gross, "equity": equity,
                         "positions": len(b.positions), "stale": stale, "throttle": g,
                         "cum_costs": b.cum_costs, "cum_slippage": b.cum_slippage,
                         "cum_tax": b.cum_tax, "cum_dividends": b.cum_dividends})

    def _update_equity_row(self, day: date) -> None:
        self.book.equity.pop()
        self._append_equity_row(day)

    def _value_at_open(self, day: date) -> tuple[float, float]:
        gross = 0.0
        for pos in self.book.positions.values():
            px = self.panel.open_on(pos.key, day)
            gross += pos.quantity * (px if px is not None else pos.last_price)
        return self.book.cash + gross, gross

    def _active_vetoes(self, day: date) -> tuple[set[str], bool]:
        keys, market = set(), False
        for w in self.book.windows:
            if w.kind == "veto" and w.start <= day < w.end:
                if w.key is None:
                    market = True
                else:
                    keys.add(w.key)
        return keys, market

    def _throttle(self, day: date) -> tuple[float, dict[str, float]]:
        g, per_stock = 1.0, {}
        for w in self.book.windows:
            if w.kind == "throttle" and w.start <= day < w.end:
                if w.key is None:
                    g = min(g, w.strength)
                else:
                    per_stock[w.key] = min(per_stock.get(w.key, 1.0), w.strength)
        return g, per_stock

    # -- tax ---------------------------------------------------------------------------------
    def settle_tax(self, fy: int, day: date) -> float:
        b = self.book
        if fy in b.settled_fys:
            return 0.0
        trades = [t for t in b.trades if financial_year(t["sell_date"]) == fy]
        model = self.cfg.tax_model
        if hasattr(model, "compute_year"):
            res = model.compute_year(fy, trades, b.st_carry, b.lt_carry)
            b.st_carry, b.lt_carry = res.st_loss_carried, res.lt_loss_carried
            row = res.as_dict()
            tax = res.tax
        else:
            tax = float(model.tax_due(trades))
            row = {"fy": fy_label(fy), "tax": tax}
        row["paid_on"] = day
        row["trades"] = len(trades)
        b.taxes.append(row)
        b.settled_fys.append(fy)
        if self.cfg.pay_tax and tax > 0:
            b.cash -= tax
            b.cum_tax += tax
        return tax

    def finalize(self, day: date) -> None:
        """End of a backtest: optionally liquidate at the last close, then settle this year's
        tax on realised trades."""
        b = self.book
        for pos in list(b.positions.values()):
            if pos.stale_since is not None or pos.last_mark < day:
                self._flag(day, pos, "no_price_at_end",
                           f"last bar {pos.last_mark}; marked at {pos.last_price:.2f} "
                           "(suspended or delisted)")
        if self.cfg.liquidate_at_end:
            for pos in list(b.positions.values()):
                self._sell(pos, pos.quantity, day, pos.last_price,
                           "end_of_test_stale" if pos.stale_since is not None else "end_of_test")
        self.settle_tax(financial_year(day), day)
        if b.equity and b.equity[-1]["date"] == day:
            self._update_equity_row(day)

    # -- bookkeeping -------------------------------------------------------------------------
    def _flag(self, day: date, pos: Position, flag: str, detail: str) -> None:
        self.book.flags.append({"date": day, "key": pos.key, "symbol": pos.symbol,
                                "flag": flag, "detail": detail})

    def _skip(self, day: date, o: Order, why: str) -> None:
        self.book.skipped.append({"date": day, "key": o.key, "symbol": o.symbol,
                                  "signal_code": o.signal_code, "reason": why,
                                  "as_of": o.as_of})


def _binding_limit(equity: float, slot_scale: float, cfg: BacktestConfig, med: float,
                   g: float, gross: float) -> str:
    limits = {"slot": equity * slot_scale / cfg.max_positions,
              "max_weight": equity * cfg.max_weight, "adv_cap": cfg.adv_cap * med,
              "throttle": max(g * equity - gross, 0.0)}
    return min(limits, key=limits.get)


def _fill_cost(model: Any, side: str, qty: float, price: float, day: date,
               first_today: bool) -> float:
    try:
        return model.fill_cost(side, qty, price, day, first_sell_of_day=first_today)
    except TypeError:
        return model.fill_cost(side, qty, price, day)


def _stt_part(model: Any, side: str, qty: float, price: float) -> float:
    if hasattr(model, "breakdown"):
        return model.breakdown(side, qty, price)["stt"]
    return 0.0


# -- backtest driver ---------------------------------------------------------------------------

@dataclass
class BacktestResult:
    config: BacktestConfig
    start: date
    end: date
    equity: pd.DataFrame
    trades: pd.DataFrame
    fills: pd.DataFrame
    flags: pd.DataFrame
    skipped: pd.DataFrame
    taxes: pd.DataFrame
    signals: pd.DataFrame
    open_positions: pd.DataFrame
    run_id: str | None = None
    benchmarks: pd.DataFrame | None = None
    metrics: dict[str, Any] = field(default_factory=dict)


def run_backtest(store: Store, start: date, end: date,
                 signals: pd.DataFrame | Iterable[SignalOutput] | None = None,
                 run_id: str | None = None, codes: Iterable[str] | None = None,
                 config: BacktestConfig | None = None) -> BacktestResult:
    """Simulate the account over trading days start..end. Signals come from the `signals`
    table (`run_id`, optional `codes`) unless passed in."""
    cfg = config or BacktestConfig()
    if signals is None:
        signals = store.signals(run_id=run_id, codes=list(codes) if codes else None)
    sigs = normalise_signals(signals)
    if codes and not sigs.empty:
        sigs = sigs[sigs["signal_code"].isin(list(codes))]
    if not sigs.empty:
        horizon_end = pd.Timestamp(end).tz_localize("Asia/Kolkata") + pd.Timedelta(days=1)
        sigs = sigs[sigs["as_of"] < horizon_end].reset_index(drop=True)

    first = min([start] + ([sigs["as_of"].min().date()] if not sigs.empty else []))
    cal = Calendar.from_store(store, first - timedelta(days=10), end + timedelta(days=200),
                              cfg.exchange)
    lookback = timedelta(days=int(cfg.adv_window * 1.6) + 30)
    panel = PricePanel.load(store, start - lookback, end,
                            isins=list(sigs["isin"].dropna()) if not sigs.empty else [],
                            symbols=list(sigs.loc[sigs["isin"].isna(), "symbol"].dropna())
                            if not sigs.empty else [],
                            exchange=cfg.exchange, series=cfg.series,
                            adv_window=cfg.adv_window, adv_min_bars=cfg.adv_min_bars)
    sim = Simulator(cfg, cal, panel)
    sim.ingest(sigs)
    days = cal.between(start, end)
    if days:  # entries and exits due before the first day belong to an earlier period
        sim.book.pending = [o for o in sim.book.pending if o.fill_date >= days[0]]
    for d in days:
        sim.process_day(d)
    if days:
        sim.finalize(days[-1])
    return build_result(sim, cfg, start, end, sigs, run_id)


def build_result(sim: Simulator, cfg: BacktestConfig, start: date, end: date,
                 sigs: pd.DataFrame, run_id: str | None) -> BacktestResult:
    b = sim.book
    equity = pd.DataFrame(b.equity)
    if not equity.empty:
        equity = equity.set_index("date")
        equity.index = pd.Index(equity.index, name="date")
    open_pos = pd.DataFrame([asdict(p) for p in b.positions.values()])
    return BacktestResult(
        config=cfg, start=start, end=end, equity=equity, trades=pd.DataFrame(b.trades),
        fills=pd.DataFrame(b.fills), flags=pd.DataFrame(b.flags),
        skipped=pd.DataFrame(b.skipped), taxes=pd.DataFrame(b.taxes), signals=sigs,
        open_positions=open_pos, run_id=run_id)
