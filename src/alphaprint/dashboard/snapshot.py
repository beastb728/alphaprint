"""Save one backtest's outputs as small files the dashboard reads (re-running it is too slow
for a page load). Written to data/dashboard/backtest/ by `alphaprint dashboard snapshot`."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from alphaprint.backtest.benchmark import build_benchmarks
from alphaprint.backtest.engine import BacktestConfig, run_backtest
from alphaprint.backtest.metrics import attribution, summarize, yearly_returns
from alphaprint.core import config
from alphaprint.core.store import Store

DEFAULT_DIR = config.DATA_DIR / "dashboard" / "backtest"


def equity_frame(result) -> pd.DataFrame:
    """Daily strategy equity with Nifty and equal-weight indexed to the same start value."""
    eq = result.equity["equity"].astype(float).copy()
    eq.index = pd.to_datetime(eq.index)
    out = pd.DataFrame({"strategy": eq})
    bm = result.benchmarks
    cap = result.config.initial_capital
    if bm is not None and not bm.empty:
        for name in ("nifty", "ew"):
            col = f"{name}_ret"
            if col in bm:
                r = bm[col].copy()
                r.index = pd.to_datetime(r.index)
                r = r.reindex(out.index).fillna(0.0)
                out[name] = cap * (1 + r).cumprod()
    out.index.name = "date"
    return out


def save_backtest(store_path: Path, run_id: str, start: date, end: date,
                  out_dir: Path = DEFAULT_DIR) -> Path:
    cfg = BacktestConfig()
    with Store(store_path, read_only=True) as st:
        res = run_backtest(st, start, end, run_id=run_id, config=cfg)
        res.benchmarks = build_benchmarks(st, start - timedelta(days=120), end)
    res.metrics = summarize(res)
    out_dir.mkdir(parents=True, exist_ok=True)
    equity_frame(res).to_parquet(out_dir / "equity.parquet")
    yearly_returns(res).to_parquet(out_dir / "yearly.parquet")
    attribution(res.trades, cfg.initial_capital).to_parquet(out_dir / "attribution.parquet")
    trades = res.trades.copy()
    for c in trades.columns:  # parquet needs plain column types
        if trades[c].dtype == object:
            trades[c] = trades[c].astype(str)
    trades.to_parquet(out_dir / "trades.parquet")
    meta = {"run_id": run_id, "start": str(start), "end": str(end),
            "store": str(store_path), "created": pd.Timestamp.now(tz="Asia/Kolkata").isoformat(),
            "metrics": res.metrics}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=1, default=str))
    return out_dir
