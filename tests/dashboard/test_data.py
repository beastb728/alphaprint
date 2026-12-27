import json
import subprocess
import sys
from datetime import date

import pandas as pd
import pytest

from alphaprint.backtest.paper import paper_step
from alphaprint.core.store import Store
from alphaprint.core.timeutil import ist
from alphaprint.dashboard import data
from tests.backtest.conftest import add_stock, config, sig, weekdays

DAYS = weekdays(date(2026, 1, 1), date(2026, 3, 6))


@pytest.fixture
def work(tmp_path):
    path = tmp_path / "daily.duckdb"
    with Store(path) as st:
        add_stock(st, "AAA", days=DAYS)
        st.write_signals([sig("S1", "long_entry", ist(2026, 2, 16, 20), "AAA", hold_days=10),
                          sig("S3", "veto", ist(2026, 2, 16, 20), "BBB")],
                         run_id="daily-20260216")
        cfg = config(liquidate_at_end=False)
        paper_step(st, date(2026, 2, 16), signals_run="daily-20260216", config=cfg)
        paper_step(st, date(2026, 2, 20), signals_run="daily-20260216", config=cfg)
    return path


def test_missing_store_is_reported_not_raised_as_crash(tmp_path):
    with pytest.raises(data.StoreBusy):
        data.paper(tmp_path / "nope.duckdb")


def test_locked_store_is_reported(work):
    with Store(work), pytest.raises(data.StoreBusy):  # a writer in this process
        data.paper(work)


def test_store_locked_by_another_process_is_reported(work):
    # the evening run is a separate process holding the write lock
    code = (f"import duckdb, time; c = duckdb.connect({str(work)!r}); "
            "print('locked', flush=True); time.sleep(30)")
    holder = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "locked"
        with pytest.raises(data.StoreBusy):
            data.paper(work)
    finally:
        holder.kill()
        holder.wait()


def test_store_without_ledger_is_not_started(tmp_path):
    path = tmp_path / "empty.duckdb"
    Store(path).close()
    assert not data.paper(path).started
    assert data.accounts(path) == []


def test_paper_book_after_steps(work):
    p = data.paper(work)
    assert p.started and data.accounts(work) == ["default"]
    assert list(p.positions["symbol"]) == ["AAA"]
    assert p.cash["trade_date"].is_monotonic_increasing
    assert p.cash["trade_date"].is_unique
    assert set(p.fills["side"]) == {"buy"}
    assert isinstance(p.positions["entry_date"].iloc[0], date)  # plain dates for display


def test_latest_signals_are_the_newest_daily_run_and_day(work):
    run, df = data.latest_signals(work)
    assert run == "daily-20260216"
    assert list(df["kind"]) == ["long_entry", "veto"]  # entries first


def test_backtest_snapshot_missing_and_present(tmp_path):
    assert data.backtest(tmp_path) is None
    pd.DataFrame({"strategy": [1.0, 1.1]}).to_parquet(tmp_path / "equity.parquet")
    for name in ("yearly", "attribution", "trades"):
        pd.DataFrame({"x": [1]}).to_parquet(tmp_path / f"{name}.parquet")
    (tmp_path / "meta.json").write_text(json.dumps({"run_id": "r", "metrics": {}}))
    assert data.backtest(tmp_path).meta["run_id"] == "r"


def test_daily_reports_and_runs(tmp_path):
    (tmp_path / "2026-12-28.md").write_text("# x")
    (tmp_path / "notes.md").write_text("# not a daily report")
    (tmp_path / "runs.jsonl").write_text('{"day": "2026-12-25"}\n{"day": "2026-12-28"}\n')
    assert [p.stem for p in data.daily_reports(tmp_path)] == ["2026-12-28"]
    assert list(data.runs(tmp_path / "runs.jsonl")["day"]) == ["2026-12-28", "2026-12-25"]


def _fill(day, side, qty, price, reason, key="K1", symbol="AAA", code="S1"):
    return {"security_key": key, "symbol": symbol, "trade_date": day, "side": side,
            "quantity": qty, "price": price, "value": qty * price, "costs": 10.0,
            "reason": reason, "signal_code": code}


def test_closed_trades_pnl_and_reasons():
    fills = pd.DataFrame([
        _fill(date(2026, 1, 5), "buy", 100, 50.0, "entry"),
        _fill(date(2026, 3, 30), "sell", 100, 60.0, "hold_days"),
        _fill(date(2026, 2, 2), "buy", 10, 100.0, "entry", key="K2", symbol="BBB"),
        _fill(date(2026, 2, 9), "sell", 10, 90.0, "veto", key="K2", symbol="BBB"),
        _fill(date(2026, 3, 1), "buy", 5, 10.0, "entry", key="K3", symbol="OPEN"),  # still held
    ])
    entries = pd.DataFrame([
        {"security_key": "K1", "fill_date": date(2026, 1, 5), "signal_code": "S1",
         "reason": "promoter market buy Rs2.00cr; 1 insider(s)"},
        {"security_key": "K2", "fill_date": date(2026, 2, 2), "signal_code": "S1",
         "reason": "director market buy Rs0.50cr; 1 insider(s)"},
    ])
    exits = pd.DataFrame([{"security_key": "K2", "step_date": date(2026, 2, 6),
                           "signal_code": "S6", "reason": "promoter pledge invocation"}])
    t = data.closed_trades(fills, entries, exits).set_index("symbol")
    assert list(t.index) == ["AAA", "BBB"]  # the open position is not a finished trade
    assert t.loc["AAA", "pnl"] == pytest.approx(6000 - 5000 - 20)
    assert t.loc["AAA", "return"] == pytest.approx(980 / 5000)
    assert t.loc["AAA", "why_sold"] == "Time limit reached"
    assert t.loc["AAA", "why_bought"].startswith("A promoter (owner) bought ₹2.00 Cr")
    assert t.loc["BBB", "why_bought"].startswith("A director bought ₹50 lakh")
    assert "Lenders seized" in t.loc["BBB", "why_sold"]
    assert t.loc["BBB", "days_held"] == 7


def test_partial_sells_close_the_trade_only_when_all_is_sold():
    fills = pd.DataFrame([
        _fill(date(2026, 1, 5), "buy", 100, 50.0, "entry"),
        _fill(date(2026, 1, 20), "sell", 40, 55.0, "throttle"),
    ])
    assert data.closed_trades(fills, pd.DataFrame(), pd.DataFrame()).empty
    fills = pd.concat([fills, pd.DataFrame([_fill(date(2026, 2, 1), "sell", 60, 52.0,
                                                  "hold_days")])])
    t = data.closed_trades(fills, pd.DataFrame(), pd.DataFrame())
    assert len(t) == 1
    assert t["pnl"].iloc[0] == pytest.approx(40 * 55 + 60 * 52 - 5000 - 30)


def test_plain_reason_falls_back_to_raw_text():
    assert data.plain_reason("S9", "something new") == "something new"
    assert data.plain_reason("S1", None) is None
    assert data.plain_reason("S3", "asm_st entry (stage I); 5-session run-up +24.6%") \
        .startswith("NSE put the stock under short-term surveillance")


def test_paper_holdings_say_why_they_were_bought(work):
    p = data.paper(work)
    assert p.positions["why_bought"].iloc[0]  # filled from the entry order


def test_paper_holdings_have_price_history_since_buying(work):
    p = data.paper(work)
    closes = p.sparks["AAA"]
    assert len(closes) >= 2  # bought 17 Feb, held to the 20 Feb step
