"""`alphaprint engine ...` mounts the two data-engine workstreams' CLIs (owned by the coordinator).

Market data: alphaprint/engine/market/cli.py exposes `app`  -> `alphaprint engine market ...`
Filings:     alphaprint/engine/filings/cli.py exposes `app` -> `alphaprint engine filings ...`
"""

from __future__ import annotations

import importlib

import typer

app = typer.Typer(no_args_is_help=True, help="Data engine collectors")

for _name in ("market", "filings"):
    try:
        _mod = importlib.import_module(f"alphaprint.engine.{_name}.cli")
    except ModuleNotFoundError as exc:
        if exc.name != f"alphaprint.engine.{_name}.cli":
            raise
        continue
    app.add_typer(_mod.app, name=_name)
