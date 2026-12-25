from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from alphaprint.core.models import SignalKind
from alphaprint.crypto.data import seed_unlocks
from alphaprint.crypto.signals import S7Params, S8Params, run_s7, run_s8, s8_frame, unlock_windows
from alphaprint.crypto.unlocks import CATEGORIES, UnlockCalendarError, load_unlocks, store_unlocks

HEADER = "token,date,amount,pct_supply,category,source_url,known_since,superseded_on,note\n"


def _cal(tmp_path: Path, rows: list[str]) -> pd.DataFrame:
    p = tmp_path / "u.csv"
    p.write_text(HEADER + "\n".join(rows) + "\n")
    return load_unlocks(p)


def utc(*a) -> datetime:
    return datetime(*a, tzinfo=UTC)


# -- calendar -----------------------------------------------------------------------------------
def test_seeded_calendar_is_valid(store):
    df = load_unlocks()
    assert len(df) > 500
    assert set(df["category"]) <= set(CATEGORIES)
    assert df["source_url"].str.startswith("http").all()
    assert (df["known_since"] <= df["date"]).all()
    assert df["event_id"].is_unique
    assert {"ARB", "OP", "APT", "TIA", "PYTH", "ENA", "STRK", "DYDX", "APE", "JUP"} <= set(
        df["token"])
    assert store_unlocks(store, df) == len(df)


def test_seed_generator_month_ends():
    rule = seed_unlocks.Rule("X", 1e9, "team", date(2023, 6, 30), 1.0, 3, month_end=True)
    assert seed_unlocks._dates(rule) == [date(2023, 6, 30), date(2023, 7, 31),
                                         date(2023, 8, 31)]


def test_calendar_validation(tmp_path):
    with pytest.raises(UnlockCalendarError):
        _cal(tmp_path, ["X,2024-01-01,1,1,founders,http://a,2023-01-01,,"])
    with pytest.raises(UnlockCalendarError):
        _cal(tmp_path, ["X,2024-01-01,1,1,team,http://a,,,"])
    with pytest.raises(UnlockCalendarError):
        _cal(tmp_path, ["X,2024-01-01,1,1,team,http://a,2024-02-01,,"])


# -- S7 ------------------------------------------------------------------------------------------
def test_s7_window(tmp_path):
    cal = _cal(tmp_path, ["X,2024-06-01,30,3.0,team,http://a,2023-01-01,,"])
    out = run_s7(cal, date(2024, 1, 1), date(2024, 12, 31))
    assert len(out) == 1
    o = out[0]
    assert o.kind is SignalKind.VETO and o.signal_code == "S7" and o.symbol == "X"
    assert o.as_of == utc(2024, 5, 2) and o.expires_at == utc(2024, 6, 15)
    assert o.event_ids == cal["event_id"].tolist()


def test_s7_threshold_categories_and_aggregation(tmp_path):
    cal = _cal(tmp_path, [
        "A,2024-06-01,1,0.6,team,http://a,2023-01-01,,",
        "A,2024-06-01,1,0.6,investor,http://a,2023-01-01,,",  # together 1.2% >= 1%
        "B,2024-06-01,1,0.6,team,http://a,2023-01-01,,",  # 0.6% alone: no veto
        "C,2024-06-01,1,9.0,ecosystem,http://a,2023-01-01,,",  # ecosystem never vetoes
    ])
    out = run_s7(cal, date(2024, 1, 1), date(2024, 12, 31))
    assert [o.symbol for o in out] == ["A"]
    assert len(out[0].event_ids) == 2
    assert run_s7(cal, date(2024, 1, 1), date(2024, 12, 31), S7Params(min_pct_supply=0.5))


def test_s7_point_in_time(tmp_path):
    cal = _cal(tmp_path, [
        # schedule only published 2024-05-20: veto starts the next day, not 30 days before
        "L,2024-06-01,1,2.0,team,http://a,2024-05-20,,",
        # postponed on 2024-05-10: veto ends then
        "P,2024-06-01,1,2.0,team,http://a,2023-01-01,2024-05-10,",
        # postponed before the window would open: no veto at all
        "Q,2024-06-01,1,2.0,team,http://a,2023-01-01,2024-04-01,",
    ])
    out = {o.symbol: o for o in run_s7(cal, date(2024, 1, 1), date(2024, 12, 31))}
    assert out["L"].as_of == utc(2024, 5, 21)
    assert out["P"].as_of == utc(2024, 5, 2) and out["P"].expires_at == utc(2024, 5, 10)
    assert "Q" not in out


def test_s7_merges_overlapping_monthly_windows(tmp_path):
    rows = [f"M,2024-{m:02d}-12,1,2.0,investor,http://a,2023-01-01,," for m in (1, 2, 3)]
    out = run_s7(_cal(tmp_path, rows), date(2023, 1, 1), date(2024, 12, 31))
    assert len(out) == 1
    assert out[0].as_of == utc(2023, 12, 13) and out[0].expires_at == utc(2024, 3, 26)
    assert len(out[0].event_ids) == 3
    w = unlock_windows(_cal(tmp_path, rows))
    assert len(w) == 3


def test_s7_on_seed_calendar_has_known_cases():
    cal = load_unlocks()
    out = {(o.symbol, o.as_of.date()) for o in run_s7(cal, date(2020, 1, 1), date(2027, 12, 31))}
    assert ("ARB", date(2024, 2, 15)) in out  # 11.1% cliff on 2024-03-16
    syms = {s for s, _ in out}
    assert "XRP" not in syms  # escrow releases are category other
    # dYdX: the original Feb 2023 date gave a veto only until the 2023-01-25 postponement
    dydx = [o for o in run_s7(cal, date(2023, 1, 1), date(2023, 2, 28)) if o.symbol == "DYDX"]
    assert dydx and dydx[0].expires_at == utc(2023, 1, 25)


# -- S8 ------------------------------------------------------------------------------------------
def _features(n: int = 40, **cols) -> pd.DataFrame:
    days = pd.date_range("2024-01-01", periods=n, freq="D")
    df = pd.DataFrame({"day": days.date})
    for c in ("btc_basis_ann", "eth_basis_ann", "btc_funding_ann", "eth_funding_ann",
              "btc_rr25", "eth_rr25"):
        v = cols.get(c, np.nan)
        df[c] = v if np.ndim(v) else [v] * n
    return df


def test_s8_quiet_market_no_output():
    f = _features(btc_basis_ann=0.08, eth_basis_ann=0.09, btc_funding_ann=0.11)
    assert run_s8(f, date(2024, 1, 1), date(2024, 2, 9)) == []


def test_s8_extreme_carry():
    f = _features(btc_basis_ann=0.45, eth_basis_ann=0.30)
    out = run_s8(f, date(2024, 1, 1), date(2024, 2, 9))
    assert out and all(o.kind is SignalKind.THROTTLE and o.isin is None for o in out)
    assert out[-1].strength == pytest.approx(0.25)
    last_day = date(2024, 2, 9)
    assert out[-1].as_of == utc(2024, 2, 10)
    assert out[-1].expires_at == out[-1].as_of + timedelta(hours=36)
    assert last_day.isoformat() in out[-1].reason


def test_s8_funding_and_skew_scores():
    fr = s8_frame(_features(btc_funding_ann=0.35))
    assert fr["strength"].iloc[-1] == pytest.approx(1 - 0.75 * 0.5)
    fr = s8_frame(_features(btc_rr25=-15.0))
    assert fr["strength"].iloc[-1] == pytest.approx(1 - 0.75 * (2 / 3))
    fr = s8_frame(_features(btc_rr25=-2.0, btc_basis_ann=0.10))
    assert fr["strength"].iloc[-1] == pytest.approx(1.0)


def test_s8_no_data_no_opinion():
    fr = s8_frame(_features())
    assert fr["strength"].isna().all()
    assert run_s8(_features(), date(2024, 1, 1), date(2024, 2, 9)) == []


def test_s8_uses_only_past_data():
    base = np.full(40, 0.08)
    spike = base.copy()
    spike[30:] = 0.6  # a carry spike from day 30 on
    a = s8_frame(_features(btc_basis_ann=base))
    b = s8_frame(_features(btc_basis_ann=spike))
    pd.testing.assert_series_equal(a["strength"].iloc[:30], b["strength"].iloc[:30])
    assert b["strength"].iloc[-1] < 1.0


def test_s8_params_respected():
    f = _features(btc_basis_ann=0.30)
    loose = s8_frame(f, S8Params(carry_lo=0.30, carry_hi=0.60))
    assert loose["strength"].iloc[-1] == pytest.approx(1.0)


def test_s8_ignores_negligible_cuts():
    f = _features(btc_basis_ann=0.1505)  # score 0.002 -> strength 0.9985: not worth emitting
    assert run_s8(f, date(2024, 1, 1), date(2024, 2, 9)) == []


def test_derived_table_with_old_columns_is_rebuilt(store):
    from alphaprint.crypto import tables

    store.con.execute("CREATE TABLE cx_unlocks (token VARCHAR, date DATE, category VARCHAR, "
                      "amount DOUBLE, pct_supply DOUBLE, known_since DATE, source_url VARCHAR, "
                      "note VARCHAR, PRIMARY KEY (token, date, category))")
    assert store_unlocks(store, load_unlocks()) > 500
    cols = {r[0] for r in store.con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_name='cx_unlocks'"
    ).fetchall()}
    assert "superseded_on" in cols and cols == set(tables.UNLOCK_COLUMNS)
