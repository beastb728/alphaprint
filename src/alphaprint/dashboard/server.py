"""Alphaprint dashboard: a small read-only web app on this computer.

`alphaprint dashboard run` serves it at http://127.0.0.1:8501. The page (static/) asks this
server for JSON; every store is opened read-only per request, so the evening run can write
while the page is open (the page then says the data is being updated).
"""

from __future__ import annotations

import csv
import math
import subprocess
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import plotly
from markdown_it import MarkdownIt
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, JSONResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from alphaprint.core import config
from alphaprint.daily.config import DailyConfig
from alphaprint.dashboard import data

HERE = Path(__file__).parent
STATIC = HERE / "static"
PLOTLY_JS = Path(plotly.__file__).parent / "package_data" / "plotly.min.js"
STRESS_CSV = config.PROJECT_ROOT / "research" / "s1_stress" / "summary.csv"
# A sample paper account (built from real Oct-Dec 2026 signals) shown on request before the real
# account has data, so the page can be seen in full. Never mixed with the real account.
PREVIEW_JSON = config.DATA_DIR / "dashboard" / "preview.json"
START_CAPITAL = 1_000_000.0
_md = MarkdownIt("commonmark").enable("table")


def _clean(v):
    """JSON-safe scalars: NaN -> None, dates -> ISO strings, numpy -> Python."""
    if v is None or v is pd.NaT:
        return None
    try:
        if not isinstance(v, (list, dict, str)) and pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
        return None
    if isinstance(v, (pd.Timestamp, datetime, date)):
        return v.isoformat()[:10] if not isinstance(v, datetime) or v.time() == datetime.min.time() \
            else v.isoformat()
    if hasattr(v, "item"):
        return _clean(v.item())
    return v


def _rows(df: pd.DataFrame, cols: list[str] | None = None) -> list[dict]:
    if df is None or df.empty:
        return []
    df = df[cols] if cols else df
    return [{k: _clean(v) for k, v in r.items()} for r in df.to_dict("records")]


def _cfg() -> DailyConfig:
    return DailyConfig.from_env()


def _busy(exc: Exception) -> JSONResponse:
    return JSONResponse({"busy": True, "message": str(exc)}, status_code=503)


def _next_run() -> str | None:
    try:
        out = subprocess.run(["systemctl", "--user", "show", "alphaprint-daily.timer",
                              "--property=NextElapseUSecRealtime", "--value"], check=False,
                             capture_output=True, text=True, timeout=3).stdout.strip()
        return out or None
    except (OSError, subprocess.SubprocessError):
        return None


# ------------------------------------------------------------------------------- endpoints

async def status(_: Request) -> JSONResponse:
    cfg = _cfg()
    last = data.runs(cfg.runs_log, n=1)
    out = {"next_run": _next_run(), "last_run": None, "preview_available": PREVIEW_JSON.exists()}
    if not last.empty:
        r = last.iloc[0]
        failed = [s["name"] for s in (r.get("steps") or []) if s.get("status") == "failed"]
        td = r.get("trading_day")
        holiday = td is not None and not pd.isna(td) and not bool(td)
        out["last_run"] = {"day": r.get("day"), "finished_at": _clean(r.get("finished_at")),
                           "holiday": holiday, "failed": failed}
    return JSONResponse(out)


def _preview(part: str) -> JSONResponse | None:
    import json
    if not PREVIEW_JSON.exists():
        return None
    body = json.loads(PREVIEW_JSON.read_text())[part]
    body["preview"] = True
    return JSONResponse(body)


async def paper(request: Request) -> JSONResponse:
    if request.query_params.get("preview") and (r := _preview("paper")):
        return r
    cfg = _cfg()
    account = request.query_params.get("account", "default")
    if not cfg.work_store.exists():
        return JSONResponse({"started": False})
    try:
        p = data.paper(cfg.work_store, account)
    except data.StoreBusy as exc:
        return _busy(exc)
    if not p.started:
        return JSONResponse({"started": False})

    cash = p.cash.copy()
    cash["trade_date"] = pd.to_datetime(cash["trade_date"])
    eq = cash.set_index("trade_date")["equity"]
    curve = pd.DataFrame({"equity": eq})
    nifty_ret = None
    if not p.nifty.empty:
        n = p.nifty.copy()
        n.index = pd.to_datetime(n.index)
        n = n.reindex(curve.index).ffill()
        base = n.dropna()
        if len(base):
            curve["nifty"] = START_CAPITAL * n / base.iloc[0]
            nifty_ret = float(base.iloc[-1] / base.iloc[0] - 1)
    last = float(eq.iloc[-1])
    prev = float(eq.iloc[-2]) if len(eq) > 1 else START_CAPITAL
    lc = cash.iloc[-1]
    summary = {
        "equity": last, "day_change": last / prev - 1, "since_start": last / START_CAPITAL - 1,
        "nifty_since_start": nifty_ret, "cash": float(lc["cash"]),
        "positions": int(lc["positions"]),
        "costs": float(lc["cum_costs"] + lc["cum_slippage"]), "tax": float(lc["cum_tax"]),
        "prices_through": _clean(pd.Timestamp(p.steps["prices_through"].iloc[-1]).date()),
        "started_on": _clean(pd.Timestamp(p.steps["step_date"].iloc[0]).date()),
    }
    pos = p.positions.copy()
    if not pos.empty:
        pos["ret"] = pos["last_price"] / pos["entry_price"] - 1
        pos["pnl"] = pos["market_value"] - pos["cost_basis"]
        pos["weight"] = pos["market_value"] / last
        pos["signal_name"] = pos["signal_code"].map(data.SIGNAL_NAMES)
    closed = p.closed
    closed_summary = None
    if not closed.empty:
        closed = closed.assign(signal_name=closed["signal_code"].map(data.SIGNAL_NAMES))
        closed_summary = {"n": len(closed), "won": int((closed["pnl"] > 0).sum()),
                          "pnl": float(closed["pnl"].sum()),
                          "avg_return": float(closed["return"].mean())}
    return JSONResponse({
        "started": True, "summary": summary,
        "curve": _rows(curve.reset_index().rename(columns={"trade_date": "date"})),
        "positions": _rows(pos, ["symbol", "signal_code", "signal_name", "entry_date",
                                 "entry_price", "last_price", "ret", "pnl", "market_value",
                                 "weight", "exit_due", "why_bought"] if not pos.empty else None),
        "closed": _rows(closed), "closed_summary": closed_summary, "sparks": p.sparks,
        "pending": _rows(p.pending, ["kind", "symbol", "signal_code", "fill_date", "reason"]
                         if not p.pending.empty else None),
        "fills": _rows(p.fills.head(200), ["trade_date", "side", "symbol", "quantity", "price",
                                           "value", "costs", "reason"]
                       if not p.fills.empty else None),
    })


async def signals(request: Request) -> JSONResponse:
    if request.query_params.get("preview") and (r := _preview("signals")):
        return r
    cfg = _cfg()
    if not cfg.work_store.exists():
        return JSONResponse({"run": None, "rows": []})
    try:
        run_id, df = data.latest_signals(cfg.work_store)
    except data.StoreBusy as exc:
        return _busy(exc)
    if not df.empty:
        df = df.copy()
        df["plain"] = [data.plain_reason(c, r) for c, r in zip(df["signal_code"], df["reason"])]
        df["signal_name"] = df["signal_code"].map(data.SIGNAL_NAMES)
        day = pd.to_datetime(df["as_of_ist"]).dt.date.max()
    else:
        day = None
    return JSONResponse({"run": run_id, "day": _clean(day), "rows": _rows(df)})


async def backtest(_: Request) -> JSONResponse:
    bt = data.backtest()
    if bt is None:
        return JSONResponse({"available": False})
    eq = bt.equity.copy()
    eq.index = pd.to_datetime(eq.index)
    split = pd.Timestamp("2023-12-29")
    yrs = (eq.index[-1] - split).days / 365.25
    v_split = float(eq[eq.index <= split]["strategy"].iloc[-1])
    holdout = (float(eq["strategy"].iloc[-1]) / v_split) ** (1 / yrs) - 1
    n_split = float(eq[eq.index <= split]["nifty"].iloc[-1])
    nifty_hold = (float(eq["nifty"].iloc[-1]) / n_split) ** (1 / yrs) - 1
    weekly = eq.resample("W-FRI").last().dropna(how="all")
    m = bt.meta["metrics"]
    yearly = bt.yearly[bt.yearly.index >= 2020].reset_index()
    return JSONResponse({
        "available": True, "run_id": bt.meta["run_id"], "created": bt.meta["created"],
        "metrics": {k: _clean(m.get(k)) for k in ("cagr", "max_drawdown", "sharpe",
                                                  "final_equity", "hit_rate",
                                                  "mean_trade_return", "avg_holding_days")},
        "holdout": holdout, "nifty_holdout": nifty_hold,
        "nifty_cagr": _clean((m.get("bench_nifty") or {}).get("cagr")),
        "ew_cagr": _clean((m.get("bench_ew") or {}).get("cagr")),
        "curve": _rows(weekly.reset_index().rename(columns={"index": "date"})),
        "yearly": _rows(yearly),
        "attribution": _rows(bt.attribution.assign(
            signal_name=bt.attribution["signal_code"].map(data.SIGNAL_NAMES))),
    })


async def stress(_: Request) -> JSONResponse:
    if not STRESS_CSV.exists():
        return JSONResponse({"rows": []})
    with STRESS_CSV.open() as f:
        rows = [{**r, **{k: float(r[k]) for k in ("cagr_full", "cagr_2020_23", "cagr_2024_26")}}
                for r in csv.DictReader(f)]
    return JSONResponse({"rows": rows})


async def studies(_: Request) -> JSONResponse:
    with (HERE / "studies.csv").open() as f:
        return JSONResponse({"rows": list(csv.DictReader(f))})


def _render(path: Path) -> HTMLResponse:
    text = path.read_text()
    # images in reports are relative to reports/: serve them through /reports/
    return HTMLResponse(_md.render(text).replace('src="', 'src="/reports-files/'))


async def report(request: Request) -> HTMLResponse:
    name = request.query_params.get("name", "")
    files = {p.name: p for p in data.research_reports()}
    if name not in files:
        return HTMLResponse("<p>Report not found.</p>", status_code=404)
    return _render(files[name])


async def daily_list(_: Request) -> JSONResponse:
    cfg = _cfg()
    runs = data.runs(cfg.runs_log)
    rows = []
    for r in runs.to_dict("records") if not runs.empty else []:
        failed = [s["name"] for s in (r.get("steps") or []) if s.get("status") == "failed"]
        td = r.get("trading_day")
        rows.append({"day": r.get("day"), "started_at": _clean(r.get("started_at")),
                     "result": "not a trading day" if td is not None and not pd.isna(td)
                     and not bool(td) else ("failed: " + ", ".join(failed)) if failed
                     else "OK"})
    return JSONResponse({"runs": rows,
                         "reports": [p.stem for p in data.daily_reports(cfg.reports_dir)]})


async def daily_report(request: Request) -> HTMLResponse:
    day = request.path_params["day"]
    files = {p.stem: p for p in data.daily_reports(_cfg().reports_dir)}
    if day not in files:
        return HTMLResponse("<p>No report for that day.</p>", status_code=404)
    return _render(files[day])


async def report_file(request: Request) -> FileResponse | HTMLResponse:
    name = request.path_params["name"].replace("%20", " ")
    path = (data.REPORTS_DIR / name).resolve()
    if path.parent != data.REPORTS_DIR.resolve() or not path.is_file() or \
            path.suffix.lower() not in (".png", ".jpg", ".svg"):
        return HTMLResponse("", status_code=404)
    return FileResponse(path)


async def index(_: Request) -> FileResponse:
    return FileResponse(STATIC / "index.html")


async def plotly_js(_: Request) -> FileResponse:
    return FileResponse(PLOTLY_JS, media_type="application/javascript")


class NoCache:
    """The page and its files change as the project changes: never let the browser keep a
    stale copy."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        async def send_nc(msg):
            if msg["type"] == "http.response.start":
                msg.setdefault("headers", []).append((b"cache-control", b"no-cache"))
            await send(msg)
        await self.app(scope, receive, send_nc if scope["type"] == "http" else send)


app = Starlette(routes=[
    Route("/", index),
    Route("/api/status", status), Route("/api/paper", paper), Route("/api/signals", signals),
    Route("/api/backtest", backtest), Route("/api/stress", stress),
    Route("/api/studies", studies), Route("/api/report", report),
    Route("/api/daily", daily_list), Route("/api/daily/{day}", daily_report),
    Route("/reports-files/{name:path}", report_file),
    Route("/vendor/plotly.min.js", plotly_js),
    Mount("/static", StaticFiles(directory=STATIC), name="static"),
])
app.add_middleware(NoCache)
