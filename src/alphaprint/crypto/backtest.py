"""Crypto backtest: a daily BTC/ETH core plus an altcoin sleeve, S7 vetoes and S8 throttle
applied, after exchange fees, slippage and Indian crypto tax.

Timing (point-in-time): decisions use only candles closed by the decision time, the close of
UTC day d (00:00 UTC of d+1), and signals whose as_of is at or before it. Orders fill at the
open of day d+1 (the next candle), with slippage. Equity is marked at each daily close.

Portfolio rules (deliberately low-turnover, because of the tax):
- Core: `core_weight` of equity, split BTC/ETH by `btc_share_of_core`.
- Sleeve: `sleeve_size` equal slots of `(1 - core_weight) / sleeve_size` each, filled with the
  most liquid eligible altcoins (median 30-day quote volume, at least 90 days of history, not
  vetoed by S7). Membership is rebuilt every `reconstitute_every` days with hysteresis (members
  stay while ranked inside `sleeve_keep_rank`); a member that gets vetoed or stops trading
  leaves at once and its slot sits in cash until the next rebuild.
- S8: every risky weight is multiplied by the latest active throttle strength.
- Trade a name only when its weight is off target by more than `band_rel` of the larger of
  target and current weight (and `min_trade_frac` of equity), or when entering or exiting.

Tax (India, Section 115BBH, as a parameter set):
- Each sell is one transfer: gain = proceeds - FIFO cost of acquisition. Fees are not
  deductible unless `fees_deductible`. A positive gain owes `tax_rate` (30%); a loss is
  ignored (no set-off, no carry forward).
- `tds_rate` (1%) of sell proceeds is withheld at the sell and credited against the year's tax.
- At each financial-year end (31 March) the year's tax minus TDS is paid from cash (selling
  pro rata if cash is short); excess TDS comes back `refund_lag_days` later.
- Gains are computed in USDT; INR gains would also include USD/INR moves (see report notes).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta

import numpy as np
import pandas as pd

from alphaprint.core.models import SignalKind, SignalOutput
from alphaprint.core.store import Store
from alphaprint.crypto.universe import ALTS, SPLIT_GAP_DAYS, asset_of


@dataclass(frozen=True)
class BacktestConfig:
    initial_cash: float = 1_000_000.0
    core_weight: float = 0.70
    btc_share_of_core: float = 0.60
    sleeve_size: int = 8
    sleeve_keep_rank: int = 12
    min_history_days: int = 90
    volume_window: int = 30
    reconstitute_every: int = 7
    band_rel: float = 0.20
    min_trade_frac: float = 0.005
    fee_rate: float = 0.001
    slippage: float = 0.0005
    tax_rate: float = 0.30
    tds_rate: float = 0.01
    fees_deductible: bool = False
    refund_lag_days: int = 180
    use_s7: bool = True
    use_s8: bool = False  # off: it cut after-tax CAGR from 30.7% to 11.2% in the first test
    s7_min_pct: float = 1.0
    alts: tuple[str, ...] = ALTS
    static_weights: dict[str, float] | None = None  # buy-and-hold benchmark when set
    name: str = "strategy"


@dataclass
class Result:
    name: str
    daily: pd.DataFrame  # day, equity, cash, gross, throttle, sleeve_n, vetoed
    trades: pd.DataFrame
    summary: dict = field(default_factory=dict)


# --------------------------------------------------------------------------------------------
# Data
# --------------------------------------------------------------------------------------------
def split_segments(prices: pd.DataFrame, gap_days: int = SPLIT_GAP_DAYS) -> pd.DataFrame:
    """Rename the part of a series after a gap of more than `gap_days` days to `ASSET#2`
    (Binance reused LUNAUSDT for a new token after Terra's collapse)."""
    out = []
    for asset, g in prices.sort_values(["asset", "day"]).groupby("asset"):
        days = pd.to_datetime(g["day"])
        seg = (days.diff().dt.days > gap_days).cumsum()
        g = g.copy()
        g["asset"] = [asset if s == 0 else f"{asset}#{s + 1}" for s in seg]
        out.append(g)
    return pd.concat(out, ignore_index=True) if out else prices


def load_prices(store: Store, assets: tuple[str, ...] | None = None) -> pd.DataFrame:
    """Spot daily candles as (asset, day, open, close, quote_volume), UTC days."""
    df = store.con.execute(
        "SELECT symbol, open_time, open, close, quote_volume FROM cx_klines_daily "
        "WHERE venue='binance' AND market='spot' ORDER BY symbol, open_time").df()
    if df.empty:
        return pd.DataFrame(columns=["asset", "day", "open", "close", "quote_volume"])
    df["asset"] = df["symbol"].map(asset_of)
    df["day"] = pd.to_datetime(df["open_time"], utc=True).dt.tz_convert("UTC").dt.date
    if assets:
        df = df[df["asset"].isin(assets)]
    return split_segments(df[["asset", "day", "open", "close", "quote_volume"]])


def _fy(d: date) -> int:
    return d.year if d.month >= 4 else d.year - 1


# --------------------------------------------------------------------------------------------
# Engine
# --------------------------------------------------------------------------------------------
class _Book:
    def __init__(self, cfg: BacktestConfig, assets: list[str]):
        self.cfg = cfg
        self.cash = cfg.initial_cash
        self.qty = dict.fromkeys(assets, 0.0)
        self.lots: dict[str, deque] = {a: deque() for a in assets}
        self.tax_liab: dict[int, float] = {}
        self.tds: dict[int, float] = {}
        self.refunds: list[tuple[date, float]] = []
        self.trades: list[dict] = []
        self.fees = self.tax_paid = self.tds_total = self.traded = 0.0

    def sell(self, a: str, q: float, px: float, d: date, why: str) -> None:
        q = min(q, self.qty[a])
        if q <= 1e-12:
            return
        cfg = self.cfg
        p = px * (1 - cfg.slippage)
        proceeds = q * p
        fee = proceeds * cfg.fee_rate
        tds = proceeds * cfg.tds_rate
        cost, left = 0.0, q
        lots = self.lots[a]
        while left > 1e-12 and lots:
            lq, lc = lots[0]
            take = min(lq, left)
            cost += take * lc
            left -= take
            if take >= lq - 1e-12:
                lots.popleft()
            else:
                lots[0] = (lq - take, lc)
        gain = proceeds - cost - (fee if cfg.fees_deductible else 0.0)
        tax = cfg.tax_rate * max(gain, 0.0)
        fy = _fy(d)
        self.tax_liab[fy] = self.tax_liab.get(fy, 0.0) + tax
        self.tds[fy] = self.tds.get(fy, 0.0) + tds
        self.qty[a] -= q
        if self.qty[a] < 1e-12:
            self.qty[a] = 0.0
            lots.clear()
        self.cash += proceeds - fee - tds
        self.fees += fee
        self.tds_total += tds
        self.traded += proceeds
        self.trades.append({"day": d, "asset": a, "side": "sell", "qty": q, "price": p,
                            "notional": proceeds, "fee": fee, "tds": tds, "gain": gain,
                            "tax": tax, "why": why})

    def buy(self, a: str, q: float, px: float, d: date, why: str) -> None:
        if q <= 1e-12:
            return
        cfg = self.cfg
        p = px * (1 + cfg.slippage)
        notional = q * p
        fee = notional * cfg.fee_rate
        self.cash -= notional + fee
        unit = p + (fee / q if cfg.fees_deductible else 0.0)
        self.lots[a].append((q, unit))
        self.qty[a] += q
        self.fees += fee
        self.traded += notional
        self.trades.append({"day": d, "asset": a, "side": "buy", "qty": q, "price": p,
                            "notional": notional, "fee": fee, "tds": 0.0, "gain": np.nan,
                            "tax": 0.0, "why": why})

    def value(self, px: dict[str, float]) -> float:
        return self.cash + sum(q * px[a] for a, q in self.qty.items() if q > 0 and
                               np.isfinite(px.get(a, np.nan)))

    def settle_year(self, fy: int, d: date) -> float:
        """Pay the year's tax net of TDS (or book a refund). Returns cash paid."""
        due = self.tax_liab.pop(fy, 0.0) - self.tds.pop(fy, 0.0)
        if due > 0:
            self.cash -= due
            self.tax_paid += due
            return due
        if due < 0:
            self.refunds.append((d + timedelta(days=self.cfg.refund_lag_days), -due))
        return 0.0

    def collect_refunds(self, d: date) -> None:
        keep = []
        for when, amt in self.refunds:
            if when <= d:
                self.cash += amt
            else:
                keep.append((when, amt))
        self.refunds = keep

    def raise_cash(self, px: dict[str, float], d: date) -> None:
        """Sell pro rata so cash is not negative (after a tax payment)."""
        if self.cash >= 0:
            return
        held = {a: q * px[a] for a, q in self.qty.items() if q > 0 and np.isfinite(px.get(a,
                                                                                      np.nan))}
        total = sum(held.values())
        if total <= 0:
            return
        cfg = self.cfg
        need = -self.cash / (1 - cfg.slippage - cfg.fee_rate - cfg.tds_rate) * 1.001
        frac = min(1.0, need / total)
        for a in held:
            self.sell(a, self.qty[a] * frac, px[a], d, "raise cash for tax")


def _veto_matrix(signals: list[SignalOutput], assets: list[str],
                 decision_times: list[datetime]) -> np.ndarray:
    out = np.zeros((len(decision_times), len(assets)), dtype=bool)
    by_token: dict[str, list[tuple[datetime, datetime]]] = {}
    for s in signals:
        if s.kind is SignalKind.VETO and s.symbol:
            by_token.setdefault(s.symbol.upper(), []).append(
                (s.as_of, s.expires_at or datetime.max.replace(tzinfo=UTC)))
    t = np.array([pd.Timestamp(x).value for x in decision_times])
    for j, a in enumerate(assets):
        for start, end in by_token.get(a.split("#")[0], []):
            out[:, j] |= (t >= pd.Timestamp(start).value) & (t < pd.Timestamp(end).value)
    return out


def _throttle_vector(signals: list[SignalOutput], decision_times: list[datetime]) -> np.ndarray:
    th = sorted((s for s in signals if s.kind is SignalKind.THROTTLE), key=lambda s: s.as_of)
    g = np.ones(len(decision_times))
    if not th:
        return g
    starts = np.array([pd.Timestamp(s.as_of).value for s in th])
    ends = np.array([pd.Timestamp(s.expires_at).value if s.expires_at else np.iinfo(np.int64).max
                     for s in th])
    vals = np.array([s.strength for s in th])
    for i, t in enumerate(decision_times):
        tv = pd.Timestamp(t).value
        k = np.searchsorted(starts, tv, side="right") - 1
        while k >= 0 and ends[k] <= tv:
            k -= 1  # latest still-active throttle
        if k >= 0 and starts[k] <= tv < ends[k]:
            g[i] = float(np.clip(vals[k], 0.0, 1.0))
    return g


def run_backtest(prices: pd.DataFrame, signals: list[SignalOutput], cfg: BacktestConfig,
                 start: date, end: date | None = None) -> Result:
    if prices.empty:
        raise ValueError("no prices")
    end = end or max(prices["day"])
    days = [d.date() for d in pd.date_range(start, end, freq="D")]
    assets = sorted(set(prices["asset"]))
    alts = [a for a in assets if a.split("#")[0] in cfg.alts]
    wide = prices.pivot_table(index="day", columns="asset", values=["open", "close",
                                                                     "quote_volume"])
    idx = pd.Index(days)
    op = wide["open"].reindex(index=idx, columns=assets).to_numpy()
    cl = wide["close"].reindex(index=idx, columns=assets).to_numpy()
    qv = wide["quote_volume"].reindex(index=idx, columns=assets)
    hist = np.cumsum(np.isfinite(cl), axis=0)
    # lagged rolling median volume known at each close
    vol_score = qv.rolling(cfg.volume_window, min_periods=10).median().to_numpy()
    last_close = pd.DataFrame(cl).ffill().to_numpy()
    decision_times = [datetime(d.year, d.month, d.day, tzinfo=UTC) + timedelta(days=1)
                      for d in days]
    sigs = [s for s in signals if (cfg.use_s7 or s.kind is not SignalKind.VETO)
            and (cfg.use_s8 or s.kind is not SignalKind.THROTTLE)]
    veto = _veto_matrix(sigs, assets, decision_times) if cfg.use_s7 else np.zeros(
        (len(days), len(assets)), dtype=bool)
    g = _throttle_vector(sigs, decision_times) if cfg.use_s8 else np.ones(len(days))
    col = {a: j for j, a in enumerate(assets)}
    book = _Book(cfg, assets)
    slot = (1 - cfg.core_weight) / cfg.sleeve_size if cfg.sleeve_size else 0.0
    core_w = {"BTC": cfg.core_weight * cfg.btc_share_of_core,
              "ETH": cfg.core_weight * (1 - cfg.btc_share_of_core)}
    members: list[str] = []
    pending: dict[str, float] | None = None
    rows = []
    for i, d in enumerate(days):
        px_open = {a: (op[i, j] if np.isfinite(op[i, j]) else last_close[i, j])
                   for a, j in col.items()}
        # 1. financial-year settlement and refunds, at the first open of April
        if i > 0 and d.month == 4 and d.day == 1:
            book.settle_year(_fy(d) - 1, d)
            book.raise_cash(px_open, d)
        book.collect_refunds(d)
        # 2. execute yesterday's decisions at today's open
        if pending is not None:
            equity_open = book.value(px_open)
            sells = {a: w for a, w in pending.items()}
            for a, w in sells.items():
                p = px_open[a]
                if not np.isfinite(p) or p <= 0:
                    continue
                tgt = w * equity_open / p
                if tgt < book.qty[a] - 1e-12:
                    book.sell(a, book.qty[a] - tgt, p, d, "rebalance" if w > 0 else "exit")
            buys = {}
            for a, w in pending.items():
                p = px_open[a]
                if not np.isfinite(p) or p <= 0:
                    continue
                tgt = w * equity_open / p
                if tgt > book.qty[a] + 1e-12:
                    buys[a] = (tgt - book.qty[a], p)
            cost = sum(q * p * (1 + cfg.slippage) * (1 + cfg.fee_rate) for q, p in buys.values())
            scale = min(1.0, max(book.cash, 0.0) / cost) if cost > 0 else 1.0
            for a, (q, p) in buys.items():
                book.buy(a, q * scale, p, d, "entry" if book.qty[a] == 0 else "rebalance")
            pending = None
        # 3. mark to market at the close
        px_close = {a: last_close[i, j] for a, j in col.items()}
        equity = book.value(px_close)
        gross = sum(q * px_close[a] for a, q in book.qty.items() if q > 0) / equity \
            if equity > 0 else 0.0
        # 4. decide at the close (information up to and including day d)
        if i == len(days) - 1:
            rows.append((d, equity, book.cash, gross, g[i], len(members), int(veto[i].sum())))
            break
        alive = {a: np.isfinite(cl[i, j]) for a, j in col.items()}
        if cfg.static_weights is not None:
            if i == 0:
                pending = {a: w for a, w in cfg.static_weights.items() if alive.get(a)}
            rows.append((d, equity, book.cash, gross, 1.0, 0, 0))
            continue
        cands = [a for a in alts if alive[a] and hist[i, col[a]] >= cfg.min_history_days
                 and not veto[i, col[a]] and np.isfinite(vol_score[i, col[a]])]
        ranked = sorted(cands, key=lambda a: -vol_score[i, col[a]])
        members = [m for m in members if m in cands]
        if i % cfg.reconstitute_every == 0:
            rank = {a: k for k, a in enumerate(ranked)}
            members = [m for m in members if rank[m] < cfg.sleeve_keep_rank]
            for a in ranked:
                if len(members) >= cfg.sleeve_size:
                    break
                if a not in members:
                    members.append(a)
        target = {a: w for a, w in core_w.items() if a in col and alive[a]}
        target.update({m: slot for m in members})
        target = {a: w * g[i] for a, w in target.items()}
        orders = {}
        for a in sorted(set(target) | {a for a, q in book.qty.items() if q > 0}):
            tw = target.get(a, 0.0)
            cw = book.qty[a] * px_close[a] / equity if equity > 0 and book.qty[a] > 0 else 0.0
            entering_or_exiting = (tw == 0) != (cw == 0)
            off_band = abs(cw - tw) > max(cfg.band_rel * max(cw, tw), cfg.min_trade_frac)
            if entering_or_exiting or off_band:
                orders[a] = tw
        pending = orders or None
        rows.append((d, equity, book.cash, gross, g[i], len(members), int(veto[i].sum())))
    daily = pd.DataFrame(rows, columns=["day", "equity", "cash", "gross", "throttle",
                                        "sleeve_n", "vetoed"])
    trades = pd.DataFrame(book.trades)
    res = Result(cfg.name, daily, trades)
    res.summary = summarize(res, book, cl[len(daily) - 1], assets, cfg)
    return res


def after_tax_liquidation(book: _Book, px: dict[str, float], d: date) -> float:
    """Cash left if everything were sold at `px` on `d` and all tax settled."""
    import copy

    b = copy.deepcopy(book)
    for a, q in list(b.qty.items()):
        if q > 0 and np.isfinite(px.get(a, np.nan)):
            b.sell(a, q, px[a], d, "final liquidation")
    for fy in sorted(set(b.tax_liab) | set(b.tds)):
        due = b.tax_liab.pop(fy, 0.0) - b.tds.pop(fy, 0.0)
        b.cash -= due  # negative due is a refund
    return b.cash + sum(amt for _, amt in b.refunds)


def summarize(res: Result, book: _Book, last_close: np.ndarray, assets: list[str],
              cfg: BacktestConfig) -> dict:
    d = res.daily
    eq = d["equity"].to_numpy()
    years = max((d["day"].iloc[-1] - d["day"].iloc[0]).days / 365.25, 1e-9)
    rets = pd.Series(eq).pct_change().dropna()
    dd = eq / np.maximum.accumulate(eq) - 1
    px = {a: (last_close[j] if np.isfinite(last_close[j]) else 0.0) for j, a in enumerate(assets)}
    final_day = d["day"].iloc[-1]
    after_tax = after_tax_liquidation(book, px, final_day)
    t = res.trades
    sells = t[t["side"] == "sell"] if not t.empty else t
    return {
        "name": res.name,
        "start": d["day"].iloc[0], "end": final_day,
        "final_equity": float(eq[-1]),
        "cagr": float((eq[-1] / cfg.initial_cash) ** (1 / years) - 1),
        "after_tax_value": float(after_tax),
        "after_tax_cagr": float((max(after_tax, 1e-9) / cfg.initial_cash) ** (1 / years) - 1),
        "vol": float(rets.std() * np.sqrt(365)),
        "sharpe": float(rets.mean() / rets.std() * np.sqrt(365)) if rets.std() > 0 else np.nan,
        "max_drawdown": float(dd.min()),
        "avg_gross": float(d["gross"].mean()),
        "turnover_per_year": float(book.traded / np.mean(eq) / years),
        "fees": float(book.fees), "tax_paid": float(book.tax_paid),
        "tds_withheld": float(book.tds_total),
        "n_trades": len(t),
        "n_sells": len(sells),
        "losing_sells": int((sells["gain"] < 0).sum()) if len(sells) else 0,
        "untaxed_losses": float(-sells.loc[sells["gain"] < 0, "gain"].sum()) if len(sells) else 0,
    }


def variants(base: BacktestConfig) -> list[BacktestConfig]:
    """The strategy, its ablations and the buy-and-hold benchmarks."""
    btc_eth = {"BTC": base.btc_share_of_core, "ETH": 1 - base.btc_share_of_core}
    return [
        replace(base, name="S7 only (strategy)", use_s7=True, use_s8=False),
        replace(base, name="S7+S8", use_s7=True, use_s8=True),
        replace(base, name="S8 only", use_s7=False, use_s8=True),
        replace(base, name="rules only (no signals)", use_s7=False, use_s8=False),
        replace(base, name="buy & hold BTC", static_weights={"BTC": 1.0}),
        replace(base, name="buy & hold BTC/ETH", static_weights=btc_eth),
    ]

