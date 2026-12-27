"""Read-only loaders for the dashboard. Every store is opened read-only for one query batch
and closed again, so the evening run can take its write lock; while it holds the lock a
loader returns None and the page says the data is being updated."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import duckdb
import pandas as pd

from alphaprint.core import config
from alphaprint.dashboard.snapshot import DEFAULT_DIR as BACKTEST_DIR

REPORTS_DIR = config.PROJECT_ROOT / "reports"


class StoreBusy(Exception):
    """The store is locked by a writer (the evening run) or missing."""


def _connect(path: Path) -> duckdb.DuckDBPyConnection:
    if not Path(path).exists():
        raise StoreBusy(f"{path} does not exist yet")
    try:
        con = duckdb.connect(str(path), read_only=True)
    except (duckdb.IOException, duckdb.ConnectionException) as exc:  # a writer holds the lock
        raise StoreBusy(str(exc).splitlines()[0]) from exc
    con.execute("SET memory_limit='512MB'; SET threads=2")
    return con


def _has(con, table: str) -> bool:
    return bool(con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name=?",
                            [table]).fetchone()[0])


@dataclass
class Paper:
    account: str
    steps: pd.DataFrame
    cash: pd.DataFrame  # one row per trading day: equity, cash, positions, costs
    positions: pd.DataFrame  # open positions after the latest step
    fills: pd.DataFrame
    pending: pd.DataFrame  # orders of the latest step not yet filled
    nifty: pd.Series = field(default_factory=pd.Series)  # Nifty close over the same days
    closed: pd.DataFrame = field(default_factory=pd.DataFrame)  # finished trades with P&L
    sparks: dict = field(default_factory=dict)  # symbol -> closes since it was bought

    @property
    def started(self) -> bool:
        return not self.steps.empty


_WHO = {"promoter": "a promoter (owner)", "promoter_group": "the promoter group",
        "director": "a director", "kmp": "a top executive",
        "designated_person": "a senior employee", "immediate_relative": "an insider's relative",
        "other": "an insider"}
_S1 = re.compile(r"^(?P<cats>[\w/]+) market buy Rs(?P<val>[\d.,]+)cr; (?P<n>\d+) insider\(s\)"
                 r"(?:; 63-session return (?P<ret>[+-]?[\d.]+)%)?(?:; mcap ~Rs(?P<mcap>[\d,]+)cr)?"
                 r"(?:; median value Rs(?P<liq>[\d.,]+)cr/day)?")
_S2 = re.compile(r"^preferential (?P<stage>\w+): promoters take (?P<pct>\d+)%"
                 r"(?: \((?P<inst>[^)]+)\))?(?:; daily vol [\d.]+%)?(?:; mcap ~Rs(?P<mcap>[\d,]+)cr)?")
_S3 = re.compile(r"^(?P<list>asm_lt|asm_st|gsm) (?P<what>[\w ]+?) \(stage (?P<stage>[^)]+)\)"
                 r"(?:; 5-session run-up (?P<run>[+-]?[\d.]+)%)?")
_S5 = re.compile(r"^(?P<what>[\w-]+) by (?P<agency>\w+)(?: \(now (?P<rating>[^)]+)\))?")
_S6 = re.compile(r"^promoter pledge (?P<what>creation|invocation)(?: \((?P<pct>[\d.]+)% of capital\))?")


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def _crore(value: str) -> str:
    """'2.12' (crore) -> '₹2.12 Cr'; small amounts in lakh."""
    v = float(value.replace(",", ""))
    if v >= 1:
        return f"₹{v:,.2f} Cr"
    if v >= 0.01:
        return f"₹{v * 100:.0f} lakh"
    return "under ₹1 lakh"


def plain_reason(code: str | None, reason: str | None) -> str | None:
    """The signal's reason in plain English, for readers new to this; the raw text if its
    format isn't one of these."""
    if not isinstance(reason, str):
        return reason
    if code == "S1" and (m := _S1.match(reason)):
        who = [_WHO.get(c, c.replace("_", " ")) for c in m["cats"].split("/")]
        n = int(m["n"])
        text = (f"{_cap(' and '.join(who))} bought {_crore(m['val'])} of the company's shares "
                f"with their own money on the open market"
                + (f" ({n} insiders buying)" if n > 1 else "") + ".")
        facts = []
        if m["mcap"]:
            facts.append(f"company worth about ₹{m['mcap']} Cr")
        if m["liq"]:
            facts.append(f"about ₹{m['liq']} Cr of shares trade a day")
        if m["ret"]:
            r = float(m["ret"])
            facts.append(f"share price {'up' if r >= 0 else 'down'} {abs(r):.0f}% over the last "
                         "3 months")
        return text + (" " + _cap("; ".join(facts)) + "." if facts else "")
    if code == "S2" and (m := _S2.match(reason)):
        stage = {"board_approval": "the board has approved it",
                 "egm_notice": "a shareholders' meeting has been called to approve it",
                 "allotment": "the shares have been allotted"}.get(m["stage"], m["stage"])
        what = "warrants" if m["inst"] and "warrant" in m["inst"] else "new shares"
        text = (f"The company is issuing {what} and its promoters are taking {m['pct']}% of "
                f"them, putting in fresh money ({stage}).")
        return text + (f" Company worth about ₹{m['mcap']} Cr." if m["mcap"] else "")
    if code == "S3" and (m := _S3.match(reason)):
        lst = {"asm_lt": "long-term surveillance (ASM)", "asm_st": "short-term surveillance (ASM)",
               "gsm": "graded surveillance (GSM)"}[m["list"]]
        text = f"NSE put the stock under {lst}, stage {m['stage']}"
        if m["run"]:
            text += f", after a {float(m['run']):+.0f}% move in 5 days"
        return text + ". Such stocks often fall back."
    if code == "S4" and reason.startswith("anchor 30-day unlock on "):
        return ("Big IPO anchor investors become free to sell on "
                f"{reason.split('unlock on ')[1].split(';')[0]}; prices often dip around then.")
    if code == "S5" and (m := _S5.match(reason)):
        what = {"default": "says the company defaulted on its debt",
                "issuer_not_cooperating": "says the company stopped sharing information with it"
                }.get(m["what"], "cut the company's rating sharply")
        return (f"{m['agency'].upper()} (rating agency) {what}"
                + (f"; rating now {m['rating']}" if m["rating"] else "") + ".")
    if code == "S6" and (m := _S6.match(reason)):
        if m["what"] == "invocation":
            return "Lenders seized shares the promoters had pledged for a loan."
        return ("Promoters pledged "
                + (f"{m['pct']}% of the company's shares" if m["pct"] else "their shares")
                + " as collateral for a loan.")
    return reason


SIGNAL_NAMES = {
    "S1": "insider buy", "S2": "preferential allotment", "S3": "exchange surveillance",
    "S4": "IPO anchor unlock", "S5": "credit rating action", "S6": "pledge or SEBI order",
}


def _why_sold(reason: str, detail: pd.Series | None) -> str:
    """Plain words for a sell fill's reason, with the signal that caused it when known."""
    reason = reason or ""
    if reason == "hold_days":
        return "Time limit reached"
    if reason == "throttle":
        return "Trimmed: too much of the account in the market"
    if reason == "end_of_test":
        return "Account closed"
    if reason == "veto" or reason.startswith("exit_signal"):
        if detail is not None and isinstance(detail.get("reason"), str):
            code = detail.get("signal_code") or ""
            name = SIGNAL_NAMES.get(code, code)
            return f"Warning sign ({name}): {plain_reason(code, detail['reason'])}"
        return "Warning sign"
    return reason


def _latest_before(left: pd.DataFrame, right: pd.DataFrame, left_on: str,
                   right_on: str) -> pd.DataFrame:
    """For each left row, the latest right row of the same stock at or before its date."""
    if left.empty:
        return left
    lt = left.assign(_d=pd.to_datetime(left[left_on])).sort_values("_d")
    if right.empty:
        return lt.drop(columns="_d")
    rt = right.assign(_d=pd.to_datetime(right[right_on])).sort_values("_d")
    rt = rt.drop(columns=[c for c in rt.columns if c in lt.columns and c not in
                          ("security_key", "_d")])
    out = pd.merge_asof(lt, rt, on="_d", by="security_key", direction="backward")
    return out.drop(columns="_d")


def closed_trades(fills: pd.DataFrame, entries: pd.DataFrame,
                  exits: pd.DataFrame) -> pd.DataFrame:
    """Finished trades from the fill log: a buy opens a trade, sells close it once the whole
    quantity is gone. P&L is after charges and slippage, before tax and dividends."""
    cols = ["symbol", "signal_code", "bought", "buy_price", "sold", "sell_price", "quantity",
            "invested", "proceeds", "pnl", "return", "days_held", "why_bought", "why_sold"]
    if fills.empty or not (fills["side"] == "sell").any():
        return pd.DataFrame(columns=cols)
    f = fills.copy()
    f["trade_date"] = pd.to_datetime(f["trade_date"])
    f["_order"] = (f["side"] == "sell").astype(int)  # a same-day buy comes before its sell
    f = f.sort_values(["security_key", "trade_date", "_order"])
    rows = []
    for key, g in f.groupby("security_key", sort=False):
        open_qty, cur = 0.0, None
        for r in g.itertuples(index=False):
            if r.side == "buy":
                if cur is None:
                    cur = {"security_key": key, "symbol": r.symbol, "signal_code": r.signal_code,
                           "bought": r.trade_date, "buy_qty": 0.0, "buy_value": 0.0,
                           "sell_qty": 0.0, "sell_value": 0.0, "costs": 0.0}
                cur["buy_qty"] += r.quantity
                cur["buy_value"] += r.value
                cur["costs"] += r.costs
                open_qty += r.quantity
            elif cur is not None:
                cur["sell_qty"] += r.quantity
                cur["sell_value"] += r.value
                cur["costs"] += r.costs
                open_qty -= r.quantity
                if open_qty <= 1e-6:
                    cur["sold"], cur["sell_reason"] = r.trade_date, r.reason
                    rows.append(cur)
                    cur, open_qty = None, 0.0
    if not rows:
        return pd.DataFrame(columns=cols)
    t = pd.DataFrame(rows)
    t["buy_price"] = t["buy_value"] / t["buy_qty"]
    t["sell_price"] = t["sell_value"] / t["sell_qty"]
    t["quantity"] = t["buy_qty"]
    t["invested"] = t["buy_value"]
    t["proceeds"] = t["sell_value"]
    t["pnl"] = t["sell_value"] - t["buy_value"] - t["costs"]
    t["return"] = t["pnl"] / t["buy_value"]
    t["days_held"] = (t["sold"] - t["bought"]).dt.days
    # why it was bought: the entry order that filled on the buy day (or the latest before it)
    ent = entries.rename(columns={"reason": "why_bought"})[
        ["security_key", "fill_date", "why_bought"]] if not entries.empty else entries
    t = _latest_before(t, ent, "bought", "fill_date")
    # why it was sold: for a warning-sign or exit sale, the latest warning or exit order for
    # the stock up to the sell day says which signal it was
    det = _latest_before(t[["security_key", "sold"]].reset_index(), exits, "sold", "step_date")
    det = det.set_index("index") if "index" in det else det
    why = []
    for i, reason in zip(t.index, t["sell_reason"]):
        needs_detail = reason == "veto" or str(reason).startswith("exit_signal")
        row = det.loc[i] if needs_detail and i in det.index else None
        why.append(_why_sold(reason, row))
    t["why_sold"] = why
    for c in ("bought", "sold"):
        t[c] = t[c].dt.date
    if "why_bought" not in t:
        t["why_bought"] = None
    t["why_bought"] = [plain_reason(c, r) for c, r in zip(t["signal_code"], t["why_bought"])]
    return t.sort_values("sold", ascending=False)[cols].reset_index(drop=True)


def accounts(work_store: Path) -> list[str]:
    con = _connect(work_store)
    try:
        if not _has(con, "bt_paper_steps"):
            return []
        return [r[0] for r in con.execute(
            "SELECT DISTINCT account FROM bt_paper_steps ORDER BY account").fetchall()]
    finally:
        con.close()


def paper(work_store: Path, account: str = "default") -> Paper:
    con = _connect(work_store)
    try:
        if not _has(con, "bt_paper_steps"):
            empty = pd.DataFrame()
            return Paper(account, empty, empty, empty, empty, empty)
        q = lambda sql: con.execute(sql, [account]).df()
        steps = q("SELECT step_date, processed_through, prices_through, cash, equity, positions,"
                  " new_orders, fills FROM bt_paper_steps WHERE account=? ORDER BY step_date")
        # a re-run replaces a step's rows, so take each trade date from its latest step
        cash = q("SELECT * FROM bt_paper_cash WHERE account=? QUALIFY row_number() OVER "
                 "(PARTITION BY trade_date ORDER BY step_date DESC)=1 ORDER BY trade_date")
        positions = q("SELECT p.* FROM bt_paper_positions p WHERE p.account=? AND p.step_date="
                      "(SELECT max(step_date) FROM bt_paper_steps s WHERE s.account=p.account)"
                      " ORDER BY p.market_value DESC")
        fills = q("SELECT * FROM bt_paper_fills WHERE account=? ORDER BY trade_date DESC")
        pending = q("SELECT o.* FROM bt_paper_orders o JOIN bt_paper_steps s USING (account,"
                    " step_date) WHERE o.account=? AND o.step_date=(SELECT max(step_date) FROM"
                    " bt_paper_steps x WHERE x.account=o.account) AND o.kind IN ('entry','exit')"
                    " AND o.fill_date > s.prices_through ORDER BY o.kind, o.symbol")
        entries = q("SELECT security_key, fill_date, signal_code, reason FROM bt_paper_orders "
                    "WHERE account=? AND kind='entry' QUALIFY row_number() OVER (PARTITION BY "
                    "security_key, fill_date ORDER BY step_date DESC)=1")
        exits = q("SELECT security_key, step_date, signal_code, reason FROM bt_paper_orders "
                  "WHERE account=? AND kind IN ('veto','exit')")
        if not positions.empty:
            ent = entries.rename(columns={"reason": "why_bought"})[
                ["security_key", "fill_date", "why_bought"]]
            positions = _latest_before(positions, ent, "entry_date", "fill_date")
            positions["why_bought"] = [plain_reason(c, r) for c, r in
                                       zip(positions["signal_code"], positions["why_bought"])]
            positions = positions.sort_values("market_value", ascending=False)
        closed = closed_trades(fills, entries, exits)
        sparks: dict[str, list[float]] = {}
        if not positions.empty and _has(con, "prices_daily"):
            pos_dates = pd.to_datetime(positions["entry_date"])
            isins = [i for i in positions["isin"].dropna().unique().tolist()]
            if isins:
                pxs = con.execute(
                    "SELECT isin, trade_date, close FROM prices_daily WHERE exchange = 'NSE' "
                    "AND isin IN (SELECT unnest(?::VARCHAR[])) AND trade_date >= ? "
                    "QUALIFY row_number() OVER (PARTITION BY isin, trade_date ORDER BY series) = 1 "
                    "ORDER BY trade_date", [isins, pos_dates.min().date()]).df()
                pxs["trade_date"] = pd.to_datetime(pxs["trade_date"])
                for sym, isin, d0 in zip(positions["symbol"], positions["isin"], pos_dates):
                    seg = pxs[(pxs["isin"] == isin) & (pxs["trade_date"] >= d0)]["close"]
                    sparks[sym] = [round(float(v), 2) for v in seg]
        nifty = pd.Series(dtype=float)
        if not cash.empty and _has(con, "prices_daily"):
            n = con.execute("SELECT trade_date, close FROM prices_daily WHERE upper(symbol)="
                            "'NIFTY 50' AND trade_date BETWEEN ? AND ? ORDER BY trade_date",
                            [cash.trade_date.min(), cash.trade_date.max()]).df()
            if not n.empty:
                nifty = n.drop_duplicates("trade_date").set_index("trade_date")["close"]
        for df in (steps, positions, fills, pending):  # plain dates, not midnight timestamps
            for c in df.columns:
                if c.endswith(("_date", "_due", "_through", "_mark")) and len(df):
                    df[c] = pd.to_datetime(df[c]).dt.date
        if not pending.empty:
            pending["reason"] = [plain_reason(c, r) for c, r in
                                 zip(pending["signal_code"], pending["reason"])]
        return Paper(account, steps, cash, positions, fills, pending, nifty, closed, sparks)
    finally:
        con.close()


def latest_signals(work_store: Path) -> tuple[str | None, pd.DataFrame]:
    """Signals dated on the latest as_of day of the newest daily run."""
    con = _connect(work_store)
    try:
        if not _has(con, "signals"):
            return None, pd.DataFrame()
        run = con.execute("SELECT run_id FROM signals WHERE run_id LIKE 'daily-%' "
                          "ORDER BY run_id DESC LIMIT 1").fetchone()
        if not run:
            return None, pd.DataFrame()
        df = con.execute("""
            SELECT signal_code, kind, symbol, isin, strength, hold_days,
                   (as_of AT TIME ZONE 'Asia/Kolkata') AS as_of_ist,
                   (expires_at AT TIME ZONE 'Asia/Kolkata') AS expires_ist, reason
            FROM signals WHERE run_id = ? AND (as_of AT TIME ZONE 'Asia/Kolkata')::DATE =
              (SELECT max((as_of AT TIME ZONE 'Asia/Kolkata')::DATE) FROM signals WHERE run_id=?)
            ORDER BY CASE kind WHEN 'long_entry' THEN 0 WHEN 'exit' THEN 1 ELSE 2 END,
                     signal_code, symbol""", [run[0], run[0]]).df()
        return run[0], df
    finally:
        con.close()


@dataclass
class Backtest:
    meta: dict
    equity: pd.DataFrame
    yearly: pd.DataFrame
    attribution: pd.DataFrame
    trades: pd.DataFrame


def backtest(path: Path = BACKTEST_DIR) -> Backtest | None:
    if not (path / "meta.json").exists():
        return None
    return Backtest(json.loads((path / "meta.json").read_text()),
                    pd.read_parquet(path / "equity.parquet"),
                    pd.read_parquet(path / "yearly.parquet"),
                    pd.read_parquet(path / "attribution.parquet"),
                    pd.read_parquet(path / "trades.parquet"))


def daily_reports(reports_dir: Path) -> list[Path]:
    if not reports_dir.is_dir():
        return []
    return sorted((p for p in reports_dir.glob("*.md") if re.match(r"\d{4}-\d{2}-\d{2}", p.stem)),
                  reverse=True)


def research_reports(reports_dir: Path = REPORTS_DIR) -> list[Path]:
    return sorted(reports_dir.glob("*.md")) if reports_dir.is_dir() else []


def runs(runs_file: Path, n: int = 30) -> pd.DataFrame:
    if not runs_file.exists():
        return pd.DataFrame()
    rows = [json.loads(line) for line in runs_file.read_text().splitlines() if line.strip()]
    return pd.DataFrame(rows[-n:][::-1])
