from dataclasses import replace
from datetime import date, timedelta

import pytest
from typer.testing import CliRunner

from alphaprint.core.store import Store
from alphaprint.core.timeutil import ist
from alphaprint.daily.runner import collector_args, last_runs, run_daily, signal_range

from .conftest import HOLIDAY, RUN_DAY, FakeTelegram, make_deps, sig


def steps(run):
    return {s.name: s.status for s in run.steps}


@pytest.fixture
def entry_signal(monkeypatch):
    """S1 entry for AAA on each run day at 20:00 (as_of inside the requested range)."""
    from alphaprint.signals import registry

    calls = []

    def fake(store, start, end, **kw):
        calls.append((start, end))
        return [sig("AAA", ist(end.year, end.month, end.day, 20))]

    monkeypatch.setattr(registry, "run_signals", fake)
    return calls


def test_full_run_collects_mirrors_signals_steps_and_reports(cfg, entry_signal):
    deps, collectors, tg = make_deps(cfg)
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert [c[:3] if c[0] == "engine" else c[:2] for c in collectors.calls] == [
        ["engine", "market", "daily"], ["engine", "filings", "daily"], ["crypto", "collect"]]
    assert all(v == "ok" for v in steps(run).values()), run.steps
    assert run.collected["market"]["prices_daily"] == 2
    assert run.collected["filings"] == {"events": 1}
    assert run.collected["crypto"] == {"cx_klines_daily": 1}
    # first paper step: signals start 120 days back so still-active vetoes are seen
    assert entry_signal == [(RUN_DAY - timedelta(days=120), RUN_DAY)]
    with Store(cfg.work_store, read_only=True) as w:
        assert w.signals(run_id="daily-20260305")["symbol"].tolist() == ["AAA"]
        assert w.con.execute("SELECT count(*) FROM events").fetchall()[0][0] == 5
    paper = run.step("paper").data
    assert paper["new_orders"] == 1 and paper["pending"] == 1
    text = cfg.report_path(RUN_DAY).read_text()
    assert "S1 long_entry AAA" in text and "## Failures\n- none" in text
    assert "Telegram: not sent: ALPHAPRINT_TELEGRAM_TOKEN" in text
    assert tg.sent == []  # no token configured
    assert last_runs(cfg)[0]["day"] == "2026-03-05"


def test_next_day_fills_the_order_and_reports_the_position(cfg, entry_signal):
    deps, _, _ = make_deps(cfg)
    run_daily(RUN_DAY, cfg, deps=deps)
    nxt = RUN_DAY + timedelta(days=1)
    deps, _, _ = make_deps(cfg, day=nxt)
    run = run_daily(nxt, cfg, deps=deps)
    assert entry_signal[-1] == (nxt, nxt)  # starts the day after the last paper step
    paper = run.step("paper").data
    assert [f["symbol"] for f in paper["fills"]] == ["AAA"]
    assert paper["prev_step"] == "2026-03-05"
    text = run.text
    assert "BUY AAA" in text.upper() and "open positions: 1" in text
    assert "P&L before costs" in text


def test_failed_collector_is_reported_and_holds_the_paper_step(cfg, no_signals):
    deps, _, _ = make_deps(cfg, fail=("market",))
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert steps(run)["collect:market"] == "failed"
    assert steps(run)["collect:filings"] == "ok" and steps(run)["collect:crypto"] == "ok"
    assert steps(run)["signals"] == "ok"
    assert steps(run)["paper"] == "skipped"
    text = cfg.report_path(RUN_DAY).read_text()
    assert "collect:market: exit code 1: FetchError: HTTP 503" in text
    assert "held because collect:market failed" in text
    assert last_runs(cfg)[0]["steps"][0]["status"] == "failed"


def test_crypto_failure_does_not_hold_the_equity_paper_step(cfg, no_signals):
    deps, _, _ = make_deps(cfg, fail=("crypto",))
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert steps(run)["collect:crypto"] == "failed" and steps(run)["paper"] == "ok"


def test_signals_crash_is_caught_and_holds_paper(cfg, monkeypatch):
    from alphaprint.signals import registry

    def boom(*a, **k):
        raise RuntimeError("bad payload")

    monkeypatch.setattr(registry, "run_signals", boom)
    deps, _, _ = make_deps(cfg)
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert steps(run)["signals"] == "failed" and steps(run)["paper"] == "skipped"
    assert "signals: RuntimeError: bad payload" in run.text


def test_filings_backfill_skips_filings_but_not_the_paper_step(cfg, no_signals):
    deps, collectors, _ = make_deps(cfg, backfill=True)
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert [c[0] for c in collectors.calls] == ["engine", "crypto"]
    assert steps(run)["collect:filings"] == "skipped"
    assert steps(run)["mirror:filings"] == "skipped"
    assert steps(run)["paper"] == "ok"


def test_telegram_gets_the_summary_and_errors_hide_the_token(cfg, no_signals):
    cfg = replace(cfg, telegram_token="123:SECRET", telegram_chat_id="42")
    deps, _, tg = make_deps(cfg)
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert tg.sent and tg.sent[0][1] == "42" and "Alphaprint daily: 2026-03-05" in tg.sent[0][2]
    assert run.telegram == "sent (1 message)"
    assert "Telegram: sent" in cfg.report_path(RUN_DAY).read_text()

    deps, _, _ = make_deps(cfg, telegram=FakeTelegram(RuntimeError("bad 123:SECRET")))
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert run.telegram.startswith("send failed") and "SECRET" not in run.telegram
    assert "SECRET" not in cfg.report_path(RUN_DAY).read_text()
    assert "SECRET" not in cfg.runs_log.read_text()


def test_rerun_of_the_same_day_is_idempotent(cfg, entry_signal):
    deps, _, _ = make_deps(cfg)
    run_daily(RUN_DAY, cfg, deps=deps)
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert run.step("paper").data["already"] is True
    with Store(cfg.work_store, read_only=True) as w:
        assert len(w.signals(run_id="daily-20260305")) == 1


@pytest.mark.parametrize("day", [HOLIDAY, date(2026, 3, 7)])  # holiday, Saturday
def test_non_trading_days_run_nothing(cfg, no_signals, day):
    deps, collectors, tg = make_deps(cfg, day=day)
    run = run_daily(day, cfg, deps=deps)
    assert not run.trading_day and run.steps == [] and collectors.calls == []
    assert tg.sent == [] and not cfg.report_path(day).exists()
    assert last_runs(cfg)[0]["trading_day"] is False


def test_dry_run_writes_nothing(cfg, entry_signal):
    cfg = replace(cfg, telegram_token="t", telegram_chat_id="c")
    deps, collectors, tg = make_deps(cfg)
    market_stamp = cfg.market_store.stat().st_mtime_ns
    run = run_daily(RUN_DAY, cfg, dry_run=True, deps=deps)
    assert collectors.calls == [] and tg.sent == []
    assert steps(run)["collect:market"] == "skipped"
    assert steps(run)["signals"] == "ok" and steps(run)["paper"] == "ok"
    assert not cfg.work_store.exists() and not cfg.report_path(RUN_DAY).exists()
    assert not cfg.runs_log.exists()
    assert cfg.market_store.stat().st_mtime_ns == market_stamp
    assert "DRY RUN" in run.text and "S1 long_entry AAA" in run.text


def test_early_start_is_noted(cfg, no_signals):
    deps, _, _ = make_deps(cfg, hour=18)
    run = run_daily(RUN_DAY, cfg, deps=deps)
    assert any("before 21:00" in n for n in run.notes)


def test_signal_range_and_collector_args(cfg):
    d = date(2026, 3, 5)
    assert signal_range(d, None) == d - timedelta(days=120)
    assert signal_range(d, date(2026, 3, 4)) == d
    assert signal_range(d, date(2026, 3, 2)) == date(2026, 3, 3)
    assert signal_range(d, d) == d
    assert signal_range(d, date(2025, 1, 1)) == d - timedelta(days=30)
    args = collector_args("market", cfg, date(2026, 3, 1), today=date(2026, 3, 20))
    assert args[args.index("--days") + 1] == "21"
    assert collector_args("crypto", cfg, d, d)[-1] == str(cfg.crypto_store)


def test_status_command_shows_the_last_run(cfg, no_signals, monkeypatch):
    from alphaprint.daily import cli as daily_cli
    from alphaprint.daily.config import DailyConfig

    monkeypatch.setattr(DailyConfig, "from_env", classmethod(lambda c, env=None: cfg))
    result = CliRunner().invoke(daily_cli.app, ["status"])
    assert "no daily runs recorded yet" in result.output
    deps, _, _ = make_deps(cfg, fail=("filings",))
    run_daily(RUN_DAY, cfg, deps=deps)
    result = CliRunner().invoke(daily_cli.app, ["status"])
    assert result.exit_code == 0
    assert "2026-03-05" in result.output and "1 failed step(s)" in result.output
    assert "collect:filings" in result.output and "failed" in result.output


def test_concurrent_runs_are_refused(cfg, no_signals):
    import fcntl

    cfg.reports_dir.mkdir(parents=True)
    with (cfg.reports_dir / ".daily.lock").open("w") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)
        deps, _, _ = make_deps(cfg)
        with pytest.raises(RuntimeError, match="in progress"):
            run_daily(RUN_DAY, cfg, deps=deps)
