"""The evening routine: collectors -> mirror -> signals -> paper step -> summary.

Every step returns a StepResult and never raises; a failed step is logged and reported, and later
steps run where that is safe:
- Collectors run as subprocesses (`alphaprint engine market daily`, `engine filings daily`,
  `crypto collect`), each against its own store, with output saved under reports/logs/.
- The filings collector is skipped while a filings backfill holds its store.
- The paper step is held when market or filings collection, the mirror or the signals failed:
  recording the day without its data would lose that day's signals for good (paper steps are
  idempotent and move forward only). The next run's signals start the day after the last paper
  step, so a held day is caught up then.
"""

from __future__ import annotations

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import time as _time
import traceback
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any

from alphaprint.core.store import Store
from alphaprint.core.timeutil import now_ist
from alphaprint.daily.config import DailyConfig

RUN_ID_PREFIX = "daily-"
FIRST_STEP_LOOKBACK_DAYS = 120  # paper's first step reads still-active vetoes this far back
MAX_CATCH_UP_DAYS = 30
EVENING = time(21, 0)
COLLECTOR_TIMEOUT = 3 * 3600


def run_id_for(day: date) -> str:
    return f"{RUN_ID_PREFIX}{day:%Y%m%d}"


@dataclass
class StepResult:
    name: str
    status: str  # ok | failed | skipped
    detail: str = ""
    seconds: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return self.status == "ok"


@dataclass
class DailyRun:
    day: date
    dry_run: bool
    started_at: datetime
    finished_at: datetime | None = None
    trading_day: bool = True
    calendar_note: str = ""
    notes: list[str] = field(default_factory=list)
    steps: list[StepResult] = field(default_factory=list)
    collected: dict[str, dict[str, int] | None] = field(default_factory=dict)
    report_path: Path | None = None
    telegram: str = ""
    text: str = ""

    def step(self, name: str) -> StepResult | None:
        return next((s for s in self.steps if s.name == name), None)

    @property
    def failures(self) -> list[StepResult]:
        return [s for s in self.steps if s.status == "failed"]

    def record(self) -> dict[str, Any]:
        return {
            "day": self.day.isoformat(), "dry_run": self.dry_run,
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat() if self.finished_at else None,
            "trading_day": self.trading_day, "notes": self.notes,
            "steps": [{k: v for k, v in asdict(s).items() if k != "data"} for s in self.steps],
            "report": str(self.report_path) if self.report_path else None,
            "telegram": self.telegram,
        }


# -- injectable side effects ----------------------------------------------------------------

CommandRunner = Callable[[list[str], dict[str, str], Path, int], tuple[int, str]]


def run_cli(args: list[str], env: dict[str, str], log_path: Path, timeout: int
            ) -> tuple[int, str]:
    """Run `alphaprint <args>` in a fresh interpreter; full output to log_path; returns
    (exit code, last lines of output)."""
    cmd = [sys.executable, "-c", "from alphaprint.cli import app; app()", *args]
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("w") as log:
        log.write(f"$ alphaprint {' '.join(args)}\n")
        log.flush()
        try:
            proc = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT,
                                  timeout=timeout, check=False)
            code = proc.returncode
        except subprocess.TimeoutExpired:
            log.write(f"\n[daily] timed out after {timeout} s\n")
            code = -1
    lines = log_path.read_text(errors="replace").splitlines()
    return code, "\n".join(lines[-15:])


def filings_backfill_running() -> bool:
    """True while a `filings backfill` process (which holds the filings store) is alive."""
    try:
        out = subprocess.run(["pgrep", "-f", "filings backfill"], capture_output=True,
                             text=True, check=False)
    except FileNotFoundError:
        return False
    own = {str(os.getpid())}
    return any(pid.strip() and pid.strip() not in own for pid in out.stdout.splitlines())


@dataclass
class Deps:
    run_command: CommandRunner = run_cli
    backfill_running: Callable[[], bool] = filings_backfill_running
    send: Callable[[str, str, str], int] | None = None
    now: Callable[[], datetime] = now_ist

    def __post_init__(self) -> None:
        if self.send is None:
            from alphaprint.daily.telegram import send_message

            self.send = send_message


# -- helpers ----------------------------------------------------------------------------------

@contextmanager
def _timed(run: DailyRun, name: str) -> Iterator[StepResult]:
    """Yield a StepResult (status ok unless the body changes it); exceptions become failures."""
    res = StepResult(name, "ok")
    t0 = _time.monotonic()
    try:
        yield res
    except Exception as exc:  # noqa: BLE001 (a failed step must never stop the routine)
        res.status = "failed"
        res.detail = f"{type(exc).__name__}: {exc}"
        res.data["traceback"] = traceback.format_exc(limit=5)
    res.seconds = round(_time.monotonic() - t0, 1)
    run.steps.append(res)


def table_counts(path: Path) -> dict[str, int]:
    with Store(path, read_only=True) as s:
        tables = [r[0] for r in s.con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'main' "
            "AND table_catalog = current_database()").fetchall()]
        return {t: int(s.con.execute(f'SELECT count(*) FROM "{t}"').fetchall()[0][0])
                for t in tables}


def _safe_counts(path: Path) -> dict[str, int] | None:
    try:
        return table_counts(path)
    except Exception:  # noqa: BLE001 (missing or locked store: reported as unavailable)
        return None


def check_trading_day(day: date, paths: list[Path]) -> tuple[bool, str]:
    """Is `day` an NSE session? Asks the first store that opens (Store.trading_days, which
    uses mkt_holidays past the last loaded bar); weekdays if none does."""
    for path in paths:
        if not Path(path).is_file():
            continue
        try:
            with Store(path, read_only=True) as s:
                return day in s.trading_days(day, day), f"calendar from {path}"
        except Exception:  # noqa: BLE001, S112 (locked store: try the next one)
            continue
    return day.weekday() < 5, "no store readable: weekdays used as the calendar"


def _delta(before: dict[str, int] | None, after: dict[str, int] | None
           ) -> dict[str, int] | None:
    if after is None:
        return None
    before = before or {}
    return {t: n - before.get(t, 0) for t, n in sorted(after.items())
            if n - before.get(t, 0) != 0}


# -- the routine --------------------------------------------------------------------------------

COLLECTORS = ("market", "filings", "crypto")


def collector_args(name: str, cfg: DailyConfig, day: date, today: date) -> list[str]:
    if name == "market":
        # market daily works back from today; widen the look-back for a back-dated run
        days = max(7, (today - day).days + 2)
        return ["engine", "market", "daily", "--store", str(cfg.market_store),
                "--days", str(days)]
    if name == "filings":
        return ["engine", "filings", "daily", "--store", str(cfg.filings_store)]
    return ["crypto", "collect", "--store", str(cfg.crypto_store)]


def _store_of(name: str, cfg: DailyConfig) -> Path:
    return {"market": cfg.market_store, "filings": cfg.filings_store,
            "crypto": cfg.crypto_store}[name]


def run_collectors(run: DailyRun, cfg: DailyConfig, deps: Deps) -> None:
    today = deps.now().date()
    stamp = run.started_at.strftime("%H%M%S")
    for name in COLLECTORS:
        step = f"collect:{name}"
        args = collector_args(name, cfg, run.day, today)
        store = _store_of(name, cfg)
        if run.dry_run:
            run.steps.append(StepResult(step, "skipped",
                                        f"dry run: would run `alphaprint {' '.join(args)}`"))
            continue
        if name == "filings" and deps.backfill_running():
            run.steps.append(StepResult(step, "skipped",
                                        "a filings backfill is writing the filings store; "
                                        "it catches up on its own"))
            continue
        before = _safe_counts(store)
        env = {k: v for k, v in os.environ.items() if not k.startswith("ALPHAPRINT_TELEGRAM")}
        env["ALPHAPRINT_STORE"] = str(store)
        log_path = cfg.logs_dir / f"{run.day.isoformat()}-{stamp}-{name}.log"
        with _timed(run, step) as res:
            code, tail = deps.run_command(args, env, log_path, COLLECTOR_TIMEOUT)
            res.data["log"] = str(log_path)
            res.data["tail"] = tail
            if code != 0:
                res.status = "failed"
                last = tail.strip().splitlines()[-1] if tail.strip() else ""
                res.detail = f"exit code {code}: {last}"[:300]
            else:
                res.detail = f"log {log_path}"
        run.collected[name] = _delta(before, _safe_counts(store))


def _last_paper_step(store: Store, account: str) -> date | None:
    exists = store.con.execute("SELECT count(*) FROM information_schema.tables WHERE "
                               "table_name = 'bt_paper_steps' AND table_catalog = "
                               "current_database()").fetchall()[0][0]
    if not exists:
        return None
    return store.con.execute("SELECT max(step_date) FROM bt_paper_steps WHERE account = ?",
                             [account]).fetchall()[0][0]


def signal_range(day: date, last_step: date | None) -> date:
    """First as_of date for today's signal run: the day after the last paper step (so a held
    or missed day is caught up), today on a re-run, or 120 days back before the first step."""
    if last_step is None:
        return day - timedelta(days=FIRST_STEP_LOOKBACK_DAYS)
    if last_step >= day:
        return day
    return max(last_step + timedelta(days=1), day - timedelta(days=MAX_CATCH_UP_DAYS))


def run_mirror(run: DailyRun, cfg: DailyConfig, work: Store, deps: Deps) -> None:
    from alphaprint.daily.sync import mirror

    for name, path, primary in (("market", cfg.market_store, True),
                                ("filings", cfg.filings_store, False)):
        step = f"mirror:{name}"
        if Path(path).resolve() == Path(cfg.work_store).resolve():
            run.steps.append(StepResult(step, "skipped", "merged store: nothing to mirror"))
            continue
        if name == "filings" and deps.backfill_running():
            run.steps.append(StepResult(step, "skipped",
                                        "filings store busy (backfill running); working store "
                                        "keeps its last filings copy"))
            continue
        with _timed(run, step) as res:
            copied = mirror(work, Path(path), name, primary)
            res.data["copied"] = copied
            res.detail = ", ".join(f"{t} {n:,}" for t, n in copied.items()) or "nothing"


def run_signals_step(run: DailyRun, work: Store, account: str) -> None:
    from alphaprint.signals.registry import run_signals

    with _timed(run, "signals") as res:
        run_id = run_id_for(run.day)
        start = signal_range(run.day, _last_paper_step(work, account))
        outputs = run_signals(work, start, run.day)
        work.con.execute("DELETE FROM signals WHERE run_id = ?", [run_id])
        written = work.write_signals(outputs, run_id) if outputs else 0
        new = [o for o in outputs if o.as_of.date() == run.day]
        res.data.update(run_id=run_id, start=start.isoformat(), total=len(outputs),
                        written=written, outputs=[_signal_row(o) for o in new])
        span = run.day.isoformat() if start == run.day else f"{start} .. {run.day}"
        res.detail = (f"run {run_id}, as_of {span}: {len(outputs)} signals "
                      f"({len(new)} dated {run.day})")


def _signal_row(o) -> dict[str, Any]:
    return {"code": o.signal_code, "kind": o.kind.value, "symbol": o.symbol, "isin": o.isin,
            "as_of": o.as_of.isoformat(), "strength": o.strength, "hold_days": o.hold_days,
            "expires_at": o.expires_at.isoformat() if o.expires_at else None,
            "reason": o.reason}


PAPER_BLOCKERS = ("collect:market", "collect:filings", "mirror:market", "mirror:filings",
                  "signals")


def run_paper_step(run: DailyRun, work: Store, account: str) -> None:
    from alphaprint.backtest.engine import BacktestConfig
    from alphaprint.backtest.paper import paper_step

    blockers = [s.name for s in run.steps if s.name in PAPER_BLOCKERS and s.status == "failed"]
    if run.step("signals") is None:
        blockers.append("signals (not run)")
    if blockers:
        run.steps.append(StepResult("paper", "skipped",
                                    f"held because {', '.join(blockers)} failed; the next run "
                                    "catches this day up"))
        return
    with _timed(run, "paper") as res:
        before = []
        if _last_paper_step(work, account) is not None:
            before = work.con.execute(
                "SELECT step_date, equity FROM bt_paper_steps WHERE account = ? "
                "AND step_date < ? ORDER BY step_date DESC LIMIT 1",
                [account, run.day]).fetchall()
        out = paper_step(work, run.day, account=account, signals_run=run_id_for(run.day),
                         config=BacktestConfig(liquidate_at_end=False))
        first = work.con.execute(
            "SELECT min(step_date) FROM bt_paper_steps WHERE account = ?",
            [account]).fetchall()[0][0]
        positions = out.positions
        res.data.update(
            account=out.account, already=out.already_applied, cash=out.cash, equity=out.equity,
            prev_equity=before[0][1] if before else None,
            prev_step=before[0][0].isoformat() if before else None,
            initial=BacktestConfig().initial_capital, first_step=str(first),
            prices_through=str(out.prices_through) if out.prices_through else None,
            processed=[d.isoformat() for d in out.processed_days], pending=out.pending,
            new_orders=out.new_orders, warnings=list(out.warnings),
            fills=_records(out.fills, ["trade_date", "symbol", "side", "quantity", "price",
                                       "costs", "reason"]),
            positions=_records(positions, ["symbol", "quantity", "entry_date", "entry_price",
                                           "last_price", "market_value", "exit_due",
                                           "signal_code", "stale"]),
        )
        res.detail = ("already recorded; nothing changed" if out.already_applied else
                      f"processed {', '.join(res.data['processed']) or 'no trading days'}")


def _records(df, cols: list[str]) -> list[dict[str, Any]]:
    if df is None or df.empty:
        return []
    keep = [c for c in cols if c in df.columns]
    rows = df[keep].to_dict("records")
    return [{k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in r.items()}
            for r in rows]


@contextmanager
def _run_lock(cfg: DailyConfig) -> Iterator[None]:
    cfg.reports_dir.mkdir(parents=True, exist_ok=True)
    with (cfg.reports_dir / ".daily.lock").open("w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError("another `alphaprint daily run` is in progress") from None
        yield


@contextmanager
def _work_store(cfg: DailyConfig, dry_run: bool) -> Iterator[Store]:
    """The working store; in a dry run, a throw-away copy of it."""
    if not dry_run:
        with Store(cfg.work_store) as s:
            yield s
        return
    with tempfile.TemporaryDirectory(prefix="alphaprint-daily-") as tmp:
        copy = Path(tmp) / "work.duckdb"
        if Path(cfg.work_store).is_file():
            with Store(cfg.work_store, read_only=True) as src:
                src.snapshot(copy)
        with Store(copy) as s:
            yield s


def run_daily(day: date, cfg: DailyConfig, dry_run: bool = False, deps: Deps | None = None,
              account: str = "default") -> DailyRun:
    from alphaprint.daily.summary import render

    deps = deps or Deps()
    started = deps.now()
    run = DailyRun(day=day, dry_run=dry_run, started_at=started)
    with _run_lock(cfg):
        if started.date() == day and started.time() < EVENING:
            run.notes.append(f"started at {started:%H:%M} IST, before 21:00: some of today's "
                             "files may not be published yet")
        run.trading_day, run.calendar_note = check_trading_day(
            day, [cfg.market_store, cfg.work_store])
        if not run.trading_day:
            run.notes.append(f"{day} is not an NSE trading day ({run.calendar_note}); "
                             "nothing run")
            run.finished_at = deps.now()
            if not dry_run:
                _append_record(cfg, run)
            return run

        run_collectors(run, cfg, deps)
        try:
            with _work_store(cfg, dry_run) as work:
                if dry_run:
                    run.notes.append("dry run: collectors not run; mirror, signals and paper "
                                     "ran on a temporary copy of the working store; no report "
                                     "file, no Telegram")
                run_mirror(run, cfg, work, deps)
                run_signals_step(run, work, account)
                run_paper_step(run, work, account)
        except Exception as exc:  # noqa: BLE001 (working store would not open)
            run.steps.append(StepResult("work store", "failed",
                                        f"{type(exc).__name__}: {exc}"))
        run.finished_at = deps.now()

        text = render(run, cfg)
        if dry_run:
            run.telegram = "not sent (dry run)"
        else:
            cfg.reports_dir.mkdir(parents=True, exist_ok=True)
            run.report_path = cfg.report_path(day)
            run.telegram = _send(cfg, text, deps)
            text = render(run, cfg)  # now with the Telegram outcome
            run.report_path.write_text(text)
            _append_record(cfg, run)
        run.text = text
    return run


def _send(cfg: DailyConfig, text: str, deps: Deps) -> str:
    if not cfg.telegram_token or not cfg.telegram_chat_id:
        return ("not sent: ALPHAPRINT_TELEGRAM_TOKEN / ALPHAPRINT_TELEGRAM_CHAT_ID not set "
                "(see docs/workstreams/daily.md)")
    try:
        n = deps.send(cfg.telegram_token, cfg.telegram_chat_id, text)
    except Exception as exc:  # noqa: BLE001
        msg = str(exc).replace(cfg.telegram_token, "<token>")
        return f"send failed: {msg}"
    return f"sent ({n} message{'s' if n != 1 else ''})"


def _append_record(cfg: DailyConfig, run: DailyRun) -> None:
    cfg.reports_dir.mkdir(parents=True, exist_ok=True)
    with cfg.runs_log.open("a") as fh:
        fh.write(json.dumps(run.record(), default=str) + "\n")


def last_runs(cfg: DailyConfig, n: int = 1) -> list[dict[str, Any]]:
    if not cfg.runs_log.is_file():
        return []
    lines = [ln for ln in cfg.runs_log.read_text().splitlines() if ln.strip()]
    return [json.loads(ln) for ln in lines[-n:]]

