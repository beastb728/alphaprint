"""Alphaprint dashboard (Streamlit). Start it with `alphaprint dashboard run`.

Pages: paper account, today's signals, backtest, signal research, daily reports. Everything
is read-only; data reloads every minute and on the Refresh button.
"""

from __future__ import annotations

import subprocess
from datetime import datetime
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from alphaprint.daily.config import DailyConfig
from alphaprint.dashboard import data

# Reference categorical palette, light mode (validated set; first three pass all-pairs CVD).
BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
GOOD, BAD, MUTED = "#008a17", "#ec4647", "#666666"
SERIES = {"strategy": ("Alphaprint", BLUE), "nifty": ("Nifty 50", ORANGE),
          "ew": ("All stocks, equal weight", AQUA)}

# What every signal study found. Numbers are 60-trading-day returns against matched peers
# (same size and trend, same day) unless noted; 2024-26 is the out-of-sample test.
STUDIES = [
    ("S1 insider buys (₹500–2,000 Cr)", "Live: core engine", ("+2.9% vs peers (t 3.5); "
     "backtest 10.7%/yr"), "Which insider buys work.md"),
    ("S1 stress test and placebo", "Passed", "random lookalike stocks −5% to −9%/yr",
     "S1 stress test.md"),
    ("Insider selling", "Used as S1 veto", "vetoed buys trailed kept ones by ~10%",
     "Insider selling as an exit signal.md"),
    ("S2 preferential allotments", "Live, weak", "43 trades, median −0.2%; recheck after PDFs",
     "First full backtest.md"),
    ("S3–S6 warning signals", "Live as vetoes", "surveillance, ratings, pledges, SEBI orders",
     "Warning signals event study.md"),
    ("Outside investor stakes (5%)", "No edge", "+1.0% (t 1.8); −1.1% after costs",
     "Outside investor stakes.md"),
    ("Auditor resignations", "No edge", "+4.8% (t 1.6), no consistent fall",
     "Auditor resignations.md"),
    ("Buybacks and open offers", "No edge", "jump happens overnight; −2.7% after (t −1.4)",
     "Buybacks and open offers.md"),
    ("Results surprise drift", "Real, too small", "best long rule +0.9% after costs (t 1.5)",
     "Results surprise drift.md"),
]

st.set_page_config(page_title="Alphaprint", page_icon="📈", layout="wide")


@st.cache_data(ttl=60, show_spinner=False)
def _paper(path: str, account: str):
    return data.paper(Path(path), account)


@st.cache_data(ttl=60, show_spinner=False)
def _signals(path: str):
    return data.latest_signals(Path(path))


@st.cache_data(ttl=300, show_spinner=False)
def _backtest():
    return data.backtest()


def _next_run() -> str:
    try:
        out = subprocess.run(["systemctl", "--user", "show", "alphaprint-daily.timer",
                              "--property=NextElapseUSecRealtime", "--value"],
                             check=False, capture_output=True,
                             text=True, timeout=3).stdout.strip()
        return out or "not scheduled"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def _inr(x: float) -> str:
    if pd.isna(x):
        return "–"
    if x < 0:
        return "−" + _inr(-x)
    if abs(x) >= 1e7:
        return f"₹{x / 1e7:,.2f} Cr"
    if abs(x) >= 1e5:
        return f"₹{x / 1e5:,.2f} L"
    return f"₹{x:,.0f}"


def _pct(x: float, signed: bool = True) -> str:
    return "–" if pd.isna(x) else (f"{x * 100:+.1f}%" if signed else f"{x * 100:.1f}%")


def _line_chart(df: pd.DataFrame, cols: list[str], title: str, log: bool = False,
                fmt: str = ",.0f", height: int = 380) -> go.Figure:
    fig = go.Figure()
    for c in cols:
        if c not in df:
            continue
        name, color = SERIES[c]
        fig.add_trace(go.Scatter(x=df.index, y=df[c], name=name, mode="lines",
                                 line={"color": color, "width": 2},
                                 hovertemplate=f"%{{y:{fmt}}}<extra>{name}</extra>"))
    fig.update_layout(title=title, height=height, hovermode="x unified", template="plotly_white",
                      margin={"l": 10, "r": 10, "t": 50, "b": 10},
                      legend={"orientation": "h", "y": 1.02, "x": 1, "xanchor": "right", "yanchor": "bottom"})
    fig.update_yaxes(type="log" if log else "linear", gridcolor="#eeeeee", tickformat=fmt)
    fig.update_xaxes(showgrid=False)
    return fig


def _drawdown_chart(curve: pd.Series, height: int = 220) -> go.Figure:
    dd = curve / curve.cummax() - 1
    fig = go.Figure(go.Scatter(x=dd.index, y=dd, fill="tozeroy", mode="lines",
                               line={"color": BLUE, "width": 1.5}, name="Drawdown",
                               hovertemplate="%{y:.1%}<extra>Drawdown</extra>"))
    fig.update_layout(title="Fall from the previous peak", height=height, showlegend=False,
                      template="plotly_white", margin={"l": 10, "r": 10, "t": 50, "b": 10})
    fig.update_yaxes(tickformat=".0%", gridcolor="#eeeeee")
    fig.update_xaxes(showgrid=False)
    return fig


def _status_bar(cfg: DailyConfig) -> None:
    last = data.runs(cfg.runs_log, n=1)
    left, right = st.columns(2)
    if last.empty:
        left.caption("Last evening run: none yet")
    else:
        r = last.iloc[0]
        failed = [x["name"] for x in (r.get("steps") or []) if x.get("status") == "failed"]
        td = r.get("trading_day")
        holiday = td is not None and not pd.isna(td) and not bool(td)
        state = ("not a trading day, nothing run" if holiday else
                 f"failed: {', '.join(failed)}" if failed else "all steps OK")
        left.caption(f"Last evening run: {r.get('day', '?')} · {state}")
    right.caption(f"Next scheduled run: {_next_run()}")


# --------------------------------------------------------------------------------- pages

def page_paper(cfg: DailyConfig) -> None:
    st.header("Paper account")
    if not cfg.work_store.exists():
        st.info("Paper trading hasn't taken its first step yet. The first evening run is "
                f"scheduled for {_next_run()}; this page fills in after it.")
        return
    try:
        accts = data.accounts(cfg.work_store) or ["default"]
    except data.StoreBusy as exc:
        st.info(f"The evening run is updating the data. Refresh in a minute. ({exc})")
        return
    account = st.selectbox("Account", accts) if len(accts) > 1 else accts[0]
    try:
        p = _paper(str(cfg.work_store), account)
    except data.StoreBusy as exc:
        st.info(f"The evening run is updating the data. Refresh in a minute. ({exc})")
        return
    if not p.started:
        st.info("Paper trading hasn't taken its first step yet. The first evening run is "
                f"scheduled for {_next_run()}; this page fills in after it.")
        return

    cash = p.cash.copy()
    cash["trade_date"] = pd.to_datetime(cash["trade_date"])
    cash = cash.set_index("trade_date")
    start_eq = 1_000_000.0
    eq = cash["equity"]
    last, prev = eq.iloc[-1], (eq.iloc[-2] if len(eq) > 1 else start_eq)
    nifty_ret = float("nan")
    if not p.nifty.empty:
        n = p.nifty.copy()
        n.index = pd.to_datetime(n.index)
        nifty_ret = n.iloc[-1] / n.iloc[0] - 1
    c1, c2, c3 = st.columns(3)
    c1.metric("Account value", _inr(last), _pct(last / prev - 1) + " on the last day")
    c2.metric("Since start", _pct(last / start_eq - 1))
    c3.metric("Nifty over the same days", _pct(nifty_ret))
    c4, c5, c6 = st.columns(3)
    c4.metric("Cash", _inr(cash["cash"].iloc[-1]),
              _pct(cash["cash"].iloc[-1] / last, False) + " of the account", delta_color="off")
    c5.metric("Open positions", int(cash["positions"].iloc[-1]))
    c6.metric("Costs and tax so far", _inr(cash["cum_costs"].iloc[-1]
                                            + cash["cum_slippage"].iloc[-1]
                                            + cash["cum_tax"].iloc[-1]))
    st.caption(f"Prices through {pd.Timestamp(p.steps['prices_through'].iloc[-1]).date()} · "
               f"started {pd.Timestamp(p.steps['step_date'].iloc[0]).date()} with ₹10 L · "
               "data only, not advice")

    curve = pd.DataFrame({"strategy": eq})
    if not p.nifty.empty:
        n = p.nifty.copy()
        n.index = pd.to_datetime(n.index)
        n = n.reindex(curve.index).ffill()
        curve["nifty"] = start_eq * n / n.dropna().iloc[0]
    st.plotly_chart(_line_chart(curve, ["strategy", "nifty"], "Account value vs Nifty "
                                "(same ₹10 L start)"), use_container_width=True)

    money = st.column_config.NumberColumn(format="%,.0f")
    price = st.column_config.NumberColumn(format="%.2f")
    pct = st.column_config.NumberColumn(format="percent")
    reason_col = st.column_config.TextColumn(width="large")

    st.subheader("What we hold now")
    if p.positions.empty:
        st.write("No open positions.")
    else:
        pos = p.positions.copy()
        pos["Return"] = pos["last_price"] / pos["entry_price"] - 1
        pos["Profit (₹)"] = pos["market_value"] - pos["cost_basis"]
        pos["Share of account"] = pos["market_value"] / last
        pos["Signal"] = pos["signal_code"].map(lambda c: f"{c} {data.SIGNAL_NAMES.get(c, '')}")
        hold = pos.rename(columns={
            "symbol": "Stock", "entry_date": "Bought on", "entry_price": "Buy price",
            "last_price": "Latest price", "market_value": "Value (₹)", "exit_due": "Sell due",
            "why_bought": "Why it was bought"})
        st.dataframe(hold[["Stock", "Signal", "Bought on", "Buy price", "Latest price", "Return",
                           "Profit (₹)", "Value (₹)", "Share of account", "Sell due",
                           "Why it was bought"]],
                     hide_index=True, use_container_width=True,
                     column_config={"Buy price": price, "Latest price": price, "Return": pct,
                                    "Profit (₹)": money, "Value (₹)": money,
                                    "Share of account": pct, "Why it was bought": reason_col})
        st.caption("Buy price includes slippage; profit is after buying charges, before tax. "
                   "Each stock is sold on its sell-due date, or earlier if a warning sign "
                   "appears.")
        with st.expander("Why we bought each stock, in full"):
            for r in pos.to_dict("records"):
                st.markdown(f"**{r['symbol']}**, bought {r['entry_date']} at "
                            f"₹{r['entry_price']:,.2f}: {r.get('why_bought') or 'not recorded'}")

    st.subheader("Finished trades")
    closed = p.closed
    if closed.empty:
        st.write("No trade has been closed yet. A trade closes when its stock is sold, "
                 "usually about 60 trading days after buying.")
    else:
        won = int((closed["pnl"] > 0).sum())
        t1, t2 = st.columns(2)
        t3, t4 = st.columns(2)
        t1.metric("Trades finished", len(closed))
        t2.metric("Made money", f"{won} of {len(closed)}", _pct(won / len(closed), False),
                  delta_color="off")
        t3.metric("Total profit after charges", _inr(closed["pnl"].sum()))
        t4.metric("Average return per trade", _pct(closed["return"].mean()))
        closed = closed.assign(signal_code=closed["signal_code"].map(
            lambda c: f"{c} {data.SIGNAL_NAMES.get(c, '')}"))
        done = closed.rename(columns={
            "symbol": "Stock", "signal_code": "Signal", "bought": "Bought on",
            "buy_price": "Buy price", "sold": "Sold on", "sell_price": "Sell price",
            "quantity": "Shares", "invested": "Paid (₹)", "proceeds": "Got back (₹)",
            "pnl": "Profit (₹)", "return": "Return", "days_held": "Days held",
            "why_sold": "Why it was sold", "why_bought": "Why it was bought"})
        st.dataframe(done[["Stock", "Signal", "Bought on", "Buy price", "Sold on", "Sell price",
                           "Shares", "Paid (₹)", "Got back (₹)", "Profit (₹)", "Return",
                           "Days held", "Why it was sold", "Why it was bought"]],
                     hide_index=True, use_container_width=True,
                     column_config={"Buy price": price, "Sell price": price,
                                    "Shares": st.column_config.NumberColumn(format="%,.0f"),
                                    "Paid (₹)": money, "Got back (₹)": money,
                                    "Profit (₹)": money, "Return": pct,
                                    "Why it was sold": reason_col,
                                    "Why it was bought": reason_col})
        st.caption("Profit is after brokerage, taxes on the trade (STT, stamp duty, GST) and "
                   "slippage, before capital-gains tax and dividends. Days held are calendar "
                   "days.")
        with st.expander("Why each trade was bought and sold, in full"):
            for r in closed.to_dict("records"):
                st.markdown(f"**{r['symbol']}** ({_pct(r['return'])}, {_inr(r['pnl'])}): bought "
                            f"{r['bought']} at ₹{r['buy_price']:,.2f}, sold {r['sold']} at "
                            f"₹{r['sell_price']:,.2f}.  \n"
                            f"*Bought because:* {r['why_bought'] or 'not recorded'}  \n"
                            f"*Sold because:* {r['why_sold']}")

    st.subheader("Waiting for the next open")
    if p.pending.empty:
        st.write("Nothing queued.")
    else:
        q = p.pending.rename(columns={"kind": "Order", "symbol": "Stock", "signal_code": "Signal",
                                      "fill_date": "Fills on", "reason": "Why"})
        q["Order"] = q["Order"].map({"entry": "buy", "exit": "sell"}).fillna(q["Order"])
        st.dataframe(q[["Order", "Stock", "Signal", "Fills on", "Why"]], hide_index=True,
                     use_container_width=True, column_config={"Why": reason_col})

    st.subheader("Every buy and sell (log)")
    if p.fills.empty:
        st.write("No fills yet.")
    else:
        log = p.fills.copy()
        log["reason"] = log["reason"].map({"entry": "new buy", "hold_days": "time limit",
                                           "veto": "warning sign", "throttle": "trimmed"}
                                          ).fillna(log["reason"])
        log = log.rename(columns={"trade_date": "Date", "side": "Side", "symbol": "Stock",
                                  "quantity": "Shares", "price": "Price", "value": "Value (₹)",
                                  "costs": "Charges (₹)", "reason": "Reason"})
        st.dataframe(log[["Date", "Side", "Stock", "Shares", "Price", "Value (₹)",
                          "Charges (₹)", "Reason"]], hide_index=True, use_container_width=True,
                     column_config={"Price": price, "Value (₹)": money, "Charges (₹)": money,
                                    "Shares": st.column_config.NumberColumn(format="%,.0f")})


def page_signals(cfg: DailyConfig) -> None:
    st.header("Today's signals")
    if not cfg.work_store.exists():
        st.info("No evening run has written signals yet.")
        return
    try:
        run_id, df = _signals(str(cfg.work_store))
    except data.StoreBusy as exc:
        st.info(f"The evening run is updating the data. Refresh in a minute. ({exc})")
        return
    if df.empty:
        st.info("No evening run has written signals yet.")
        return
    day = pd.to_datetime(df["as_of_ist"]).dt.date.max()
    st.caption(f"Run {run_id} · signals dated {day} · entries fill at the next open")
    kinds = df["kind"].value_counts()
    cols = st.columns(4)
    for col, (k, label) in zip(cols, [("long_entry", "Buy signals"), ("exit", "Exits"),
                                      ("veto", "Blocks (vetoes)"), ("throttle", "Throttles")]):
        col.metric(label, int(kinds.get(k, 0)))
    for kind, title in [("long_entry", "Buy signals"), ("exit", "Exit signals"),
                        ("veto", "Blocked stocks")]:
        sub = df[df["kind"] == kind]
        if sub.empty:
            continue
        st.subheader(title)
        st.dataframe(sub[["signal_code", "symbol", "strength", "hold_days", "expires_ist",
                          "reason"]], hide_index=True, use_container_width=True)


def page_backtest() -> None:
    st.header("Backtest 2020–2026")
    bt = _backtest()
    if bt is None:
        st.info("No backtest snapshot yet. Run `alphaprint dashboard snapshot`.")
        return
    m = bt.meta["metrics"]
    eq = bt.equity.copy()
    eq.index = pd.to_datetime(eq.index)
    split = eq[eq.index <= "2023-12-29"]["strategy"].iloc[-1]
    yrs = (eq.index[-1] - pd.Timestamp("2023-12-29")).days / 365.25
    holdout = (eq["strategy"].iloc[-1] / split) ** (1 / yrs) - 1
    c1, c2, c3 = st.columns(3)
    c1.metric("Per year, after costs and tax", _pct(m["cagr"], False))
    c2.metric("2024–26 (the fair test)", _pct(holdout, False))
    c3.metric("₹10 L became", _inr(m["final_equity"]))
    c4, c5, c6 = st.columns(3)
    c4.metric("Worst fall", _pct(m["max_drawdown"]))
    c5.metric("Sharpe ratio", f"{m['sharpe']:.2f}")
    c6.metric("Trades that made money", _pct(m["hit_rate"], False))
    st.caption(f"Signals run {bt.meta['run_id']} · ₹10 L start, up to 20 stocks, next-open "
               "fills, Indian charges, slippage and capital-gains tax · snapshot "
               f"{bt.meta['created'][:16]}")
    log = st.toggle("Log scale", value=True)
    st.plotly_chart(_line_chart(eq, ["strategy", "nifty", "ew"], "Growth of ₹10 L", log=log),
                    use_container_width=True)
    st.plotly_chart(_drawdown_chart(eq["strategy"]), use_container_width=True)

    st.subheader("Year by year")
    y = bt.yearly.copy()
    y = y[y.index >= 2020]
    fig = go.Figure()
    for c in ["strategy", "nifty", "ew"]:
        if c in y:
            name, color = SERIES[c]
            fig.add_trace(go.Bar(x=y.index.astype(str), y=y[c], name=name, marker_color=color,
                                 hovertemplate=f"%{{y:.1%}}<extra>{name}</extra>"))
    fig.update_layout(barmode="group", height=340, template="plotly_white", bargap=0.25,
                      bargroupgap=0.08, margin={"l": 10, "r": 10, "t": 20, "b": 10},
                      legend={"orientation": "h", "y": 1.02, "x": 1, "xanchor": "right",
                                  "yanchor": "bottom"})
    fig.update_yaxes(tickformat=".0%", gridcolor="#eeeeee", zerolinecolor="#999999")
    st.plotly_chart(fig, use_container_width=True)
    with st.expander("Table"):
        st.dataframe(y.style.format("{:+.1%}"), use_container_width=True)

    st.subheader("Which signals made the money")
    st.dataframe(bt.attribution, hide_index=True, use_container_width=True)


def page_research() -> None:
    st.header("Signal research")
    st.write("Every idea is checked the same way: returns over the next 60 trading days "
             "against similar stocks on the same day, rules picked on 2020–23 and tested on "
             "2024–26. Only ideas that hold up in 2024–26 go live.")
    tbl = pd.DataFrame(STUDIES, columns=["Study", "Verdict", "2024–26 result", "Report"])
    st.table(tbl.drop(columns="Report").set_index("Study"))
    files = {p.name: p for p in data.research_reports()}
    choice = st.selectbox("Read a report", sorted(files), index=None,
                          placeholder="Pick a report")
    if choice:
        chunk: list[str] = []
        for line in files[choice].read_text().splitlines() + [""]:
            if line.startswith("![") and "](" in line:
                st.markdown("\n".join(chunk))
                chunk = []
                img = files[choice].parent / line.split("](")[1].rstrip(")").replace("%20", " ")
                if img.exists():
                    st.image(str(img))
            else:
                chunk.append(line)
        st.markdown("\n".join(chunk))


def page_daily(cfg: DailyConfig) -> None:
    st.header("Daily reports")
    runs = data.runs(cfg.runs_log)
    if not runs.empty:
        runs["result"] = [
            "not a trading day" if r.get("trading_day") is False else
            ("failed: " + ", ".join(x["name"] for x in r["steps"] if x.get("status") == "failed"))
            if any(x.get("status") == "failed" for x in (r.get("steps") or [])) else "OK"
            for r in runs.to_dict("records")]
        runs["started"] = pd.to_datetime(runs["started_at"]).dt.strftime("%Y-%m-%d %H:%M")
        st.dataframe(runs[["day", "started", "result"]], hide_index=True,
                     use_container_width=True)
    files = data.daily_reports(cfg.reports_dir)
    if not files:
        st.info("No evening reports yet.")
        return
    choice = st.selectbox("Report", [p.stem for p in files])
    st.markdown(next(p for p in files if p.stem == choice).read_text())


def main() -> None:
    cfg = DailyConfig.from_env()
    with st.sidebar:
        st.title("Alphaprint")
        page = st.radio("Page", ["Paper account", "Today's signals", "Backtest",
                                 "Signal research", "Daily reports"], label_visibility="hidden")
        if st.button("Refresh data"):
            st.cache_data.clear()
        st.caption(f"Updated {datetime.now():%H:%M:%S}. Data only, never buy/sell advice.")
    _status_bar(cfg)
    {"Paper account": lambda: page_paper(cfg), "Today's signals": lambda: page_signals(cfg),
     "Backtest": page_backtest, "Signal research": page_research,
     "Daily reports": lambda: page_daily(cfg)}[page]()


main()
