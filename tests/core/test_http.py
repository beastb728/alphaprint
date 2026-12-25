"""Fetcher behaviour without the network: a fake session stands in for curl_cffi."""

from __future__ import annotations

import pytest
from curl_cffi.curl import CurlError

from alphaprint.core import http
from alphaprint.core.http import Fetcher, FetchError


class Resp:
    def __init__(self, status=200, content=b"ok", url="u"):
        self.status_code, self.content, self.url, self.headers = status, content, url, {}


class FakeSession:
    def __init__(self, fail_home=0, statuses=None):
        self.fail_home, self.statuses, self.calls = fail_home, list(statuses or []), []

    def get(self, url, **kw):  # only the warm-up uses get()
        self.calls.append(("WARM", url))
        if self.fail_home > 0:
            self.fail_home -= 1
            raise CurlError("connect timed out")
        return Resp()

    def request(self, method, url, **kw):
        self.calls.append((method, url, kw.get("data")))
        return Resp(self.statuses.pop(0) if self.statuses else 200, url=url)


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    monkeypatch.setattr(http.time, "sleep", lambda s: None)


def make(session, **kw):
    f = Fetcher(intervals={"example.com": 0.0}, **kw)
    f._session = session
    return f


def test_warmup_timeout_is_retried_not_raised_raw():
    s = FakeSession(fail_home=1)
    res = make(s).get("https://www.nseindia.com/api/x")
    assert res.status == 200
    assert [c[0] for c in s.calls] == ["WARM", "WARM", "GET"]


def test_warmup_that_keeps_failing_becomes_fetch_error():
    with pytest.raises(FetchError):
        make(FakeSession(fail_home=99)).get("https://www.nseindia.com/api/x")


def test_nseindia_in_is_warmed_with_its_own_home_page():
    s = FakeSession()
    f = make(s)
    f.get("https://nsearchives.nseindia.in/content/x.zip")
    assert s.calls[0] == ("WARM", "https://www.nseindia.in/")
    f._nse_warm = False  # collectors use this to force a fresh warm-up
    f.get("https://www.nseindia.com/api/y")
    assert ("WARM", "https://www.nseindia.com/") in s.calls


def test_post_is_paced_and_retried():
    s = FakeSession(statuses=[500, 200])
    res = make(s).post("https://www.example.com/list", data={"page": "2"})
    assert res.status == 200
    assert s.calls == [("POST", "https://www.example.com/list", {"page": "2"})] * 2


def test_pacing_is_shared_across_fetchers(monkeypatch, tmp_path):
    clock = {"t": 1000.0}
    slept: list[float] = []
    monkeypatch.setattr(http.time, "time", lambda: clock["t"])
    monkeypatch.setattr(http.time, "sleep", lambda s: slept.append(s))
    a, b = make(FakeSession()), make(FakeSession())  # two "processes"
    a.get("https://www.sebi.gov.in/a")
    b.get("https://www.sebi.gov.in/b")
    assert slept and abs(slept[-1] - 2.0) < 1e-6  # b waited for a's hit (SEBI: 2 s)
    assert http._host_key("https://www.crisilratings.com/x") == "crisilratings.com"
