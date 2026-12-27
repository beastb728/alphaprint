import json
from datetime import date

import pandas as pd
import pytest
from starlette.testclient import TestClient

from alphaprint.backtest.paper import paper_step
from alphaprint.core.store import Store
from alphaprint.core.timeutil import ist
from tests.backtest.conftest import add_stock, config, sig, weekdays

DAYS = weekdays(date(2026, 1, 1), date(2026, 3, 6))


@pytest.fixture
def client(tmp_path, monkeypatch):
    work = tmp_path / "daily.duckdb"
    with Store(work) as st:
        add_stock(st, "AAA", days=DAYS)
        st.write_signals([sig("S1", "long_entry", ist(2026, 2, 16, 20), "AAA", hold_days=3,
                              reason="promoter market buy Rs2.00cr; 1 insider(s)"),
                          sig("S3", "veto", ist(2026, 2, 16, 20), "BBB")],
                         run_id="daily-20260216")
        cfg = config(liquidate_at_end=False)
        paper_step(st, date(2026, 2, 16), signals_run="daily-20260216", config=cfg)
        paper_step(st, date(2026, 2, 27), signals_run="daily-20260216", config=cfg)
    reports = tmp_path / "reports"
    reports.mkdir()
    (reports / "2026-02-27.md").write_text("# Evening report\n\nAll good.")
    (reports / "runs.jsonl").write_text(json.dumps({"day": "2026-02-27", "trading_day": True,
                                                    "steps": [{"name": "signals",
                                                               "status": "ok"}]}) + "\n")
    bt = tmp_path / "bt"
    bt.mkdir()
    idx = pd.to_datetime(["2023-12-01", "2023-12-29", "2024-06-28", "2026-12-24"])
    pd.DataFrame({"strategy": [1e6, 1.2e6, 1.3e6, 1.6e6], "nifty": [1e6, 1.1e6, 1.15e6, 1.3e6],
                  "ew": [1e6, 1.1e6, 1.2e6, 1.4e6]}, index=idx).rename_axis("date") \
        .to_parquet(bt / "equity.parquet")
    pd.DataFrame({"strategy": [0.1]}, index=pd.Index([2024], name="year")) \
        .to_parquet(bt / "yearly.parquet")
    pd.DataFrame({"signal_code": ["S1"], "trades": [3]}).to_parquet(bt / "attribution.parquet")
    pd.DataFrame({"x": [1]}).to_parquet(bt / "trades.parquet")
    (bt / "meta.json").write_text(json.dumps({"run_id": "r", "created": "2026-12-27",
                                              "metrics": {"cagr": 0.2, "sharpe": 1.0}}))
    monkeypatch.setenv("ALPHAPRINT_DAILY_WORK_STORE", str(work))
    monkeypatch.setenv("ALPHAPRINT_DAILY_REPORTS", str(reports))
    from alphaprint.dashboard import data, server
    monkeypatch.setattr(data, "BACKTEST_DIR", bt)
    monkeypatch.setattr(data.backtest, "__defaults__", (bt,))
    return TestClient(server.app)


def test_page_and_assets_load(client):
    r = client.get("/")
    assert r.status_code == 200 and "Alphaprint" in r.text
    assert r.headers["cache-control"] == "no-cache"
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/vendor/plotly.min.js").status_code == 200


def test_paper_endpoint(client):
    d = client.get("/api/paper").json()
    assert d["started"] is True
    assert d["summary"]["equity"] > 0
    assert d["curve"] and d["closed"]  # the 3-session hold has finished by 27 Feb
    assert d["closed"][0]["why_bought"].startswith("A promoter (owner) bought ₹2.00 Cr")
    assert d["closed_summary"]["n"] == 1
    assert isinstance(d["sparks"], dict)


def test_signals_and_reports_endpoints(client):
    s = client.get("/api/signals").json()
    assert s["run"] == "daily-20260216" and {r["kind"] for r in s["rows"]} == {"long_entry",
                                                                              "veto"}
    daily = client.get("/api/daily").json()
    assert daily["reports"] == ["2026-02-27"] and daily["runs"][0]["result"] == "OK"
    assert "<h1>Evening report</h1>" in client.get("/api/daily/2026-02-27").text
    assert client.get("/api/daily/../../etc").status_code == 404


def test_backtest_stress_and_studies(client):
    b = client.get("/api/backtest").json()
    assert b["available"] and b["holdout"] > 0 and b["curve"]
    assert client.get("/api/stress").json()["rows"]
    st = client.get("/api/studies").json()["rows"]
    assert any(r["status"] == "live" for r in st)
    assert client.get("/api/report", params={"name": st[0]["report"]}).status_code == 200
    assert client.get("/api/report", params={"name": "../pyproject.toml"}).status_code == 404


def test_report_files_cannot_escape_reports_folder(client):
    assert client.get("/reports-files/../pyproject.toml").status_code == 404


def test_preview_is_served_only_when_asked_and_marked(client, tmp_path, monkeypatch):
    from alphaprint.dashboard import server
    prev = tmp_path / "preview.json"
    prev.write_text(json.dumps({"paper": {"started": True, "summary": {}}, "signals": {"rows": []}}))
    monkeypatch.setattr(server, "PREVIEW_JSON", prev)
    assert client.get("/api/status").json()["preview_available"] is True
    assert client.get("/api/paper?preview=1").json()["preview"] is True
    assert "preview" not in client.get("/api/paper").json()  # the real account is never mixed
