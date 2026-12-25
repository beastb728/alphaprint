"""The token-unlock calendar: `data/unlocks.csv`, its loader and validation.

Columns: token, date, amount, pct_supply, category, source_url (required) and known_since,
superseded_on, note (point-in-time extras). See `data/seed_unlocks.py` for conventions and how
the seed rows were derived.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from alphaprint.core.models import make_event_id
from alphaprint.core.store import Store
from alphaprint.crypto import tables

CSV_PATH = Path(__file__).parent / "data" / "unlocks.csv"
CATEGORIES = ("team", "investor", "ecosystem", "other")
REQUIRED = ("token", "date", "amount", "pct_supply", "category", "source_url")
SOURCE = "crypto_unlocks"


class UnlockCalendarError(ValueError):
    pass


def load_unlocks(path: str | Path = CSV_PATH) -> pd.DataFrame:
    """Read and validate the calendar. Dates come back as `datetime.date`."""
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise UnlockCalendarError(f"{path}: missing columns {missing}")
    for col in ("known_since", "superseded_on", "note"):
        if col not in df.columns:
            df[col] = ""
    df["token"] = df["token"].str.strip().str.upper()
    df["category"] = df["category"].str.strip().str.lower()
    bad = sorted(set(df["category"]) - set(CATEGORIES))
    if bad:
        raise UnlockCalendarError(f"unknown categories {bad}; allowed {CATEGORIES}")
    try:
        df["date"] = pd.to_datetime(df["date"], format="%Y-%m-%d").dt.date
    except ValueError as exc:
        raise UnlockCalendarError(f"bad date: {exc}") from exc
    if (df["known_since"].str.strip() == "").any():
        rows = df.index[df["known_since"].str.strip() == ""].tolist()[:5]
        raise UnlockCalendarError(f"known_since is required (rows {rows})")
    df["known_since"] = pd.to_datetime(df["known_since"], format="%Y-%m-%d").dt.date
    sup = df["superseded_on"].str.strip()
    df["superseded_on"] = [pd.Timestamp(v).date() if v else None for v in sup]
    for col in ("amount", "pct_supply"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
        if df[col].isna().any() or (df[col] < 0).any():
            raise UnlockCalendarError(f"{col} must be a non-negative number")
    if (df["pct_supply"] > 100).any():
        raise UnlockCalendarError("pct_supply is a percent of total supply (0-100)")
    if (df["known_since"] > df["date"]).any():
        raise UnlockCalendarError("known_since after the unlock date")
    df["event_id"] = [
        make_event_id(SOURCE, "token_unlock", f"{t}|{d}|{c}|{k}")
        for t, d, c, k in zip(df["token"], df["date"], df["category"], df["known_since"],
                              strict=True)
    ]
    return df.sort_values(["token", "date", "category"]).reset_index(drop=True)


def store_unlocks(store: Store, df: pd.DataFrame) -> int:
    return tables.upsert(store, "cx_unlocks", df.drop(columns=["event_id"], errors="ignore"))


def coverage(df: pd.DataFrame) -> pd.DataFrame:
    """Per token: rows, date range, and the team+investor share of supply still scheduled."""
    live = df[df["superseded_on"].isna()]
    ti = live[live["category"].isin(["team", "investor"])]
    g = live.groupby("token").agg(rows=("date", "size"), first=("date", "min"),
                                  last=("date", "max"))
    g["team_investor_pct"] = ti.groupby("token")["pct_supply"].sum().reindex(g.index).fillna(0)
    return g.reset_index()
