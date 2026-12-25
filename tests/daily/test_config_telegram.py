import json
import urllib.error
from io import BytesIO
from pathlib import Path

import pytest

from alphaprint.daily.config import DailyConfig, environment, read_env_file
from alphaprint.daily.telegram import TelegramError, chunks, send_message


def test_defaults_are_the_dev_stores():
    cfg = DailyConfig.from_env({})
    assert cfg.market_store.name == "market.duckdb"
    assert cfg.filings_store.name == "filings.duckdb"
    assert cfg.crypto_store.name == "crypto.duckdb"
    assert cfg.work_store.name == "daily.duckdb"
    assert not cfg.merged
    assert cfg.telegram_token is None


def test_one_setting_switches_to_the_merged_store():
    cfg = DailyConfig.from_env({"ALPHAPRINT_DAILY_STORE": "/x/store.duckdb"})
    assert {cfg.market_store, cfg.filings_store, cfg.crypto_store, cfg.work_store} == {
        Path("/x/store.duckdb")}
    assert cfg.merged


def test_per_store_override_beats_the_merged_setting():
    cfg = DailyConfig.from_env({"ALPHAPRINT_DAILY_STORE": "/x/s.duckdb",
                                "ALPHAPRINT_DAILY_WORK_STORE": "/y/w.duckdb"})
    assert cfg.work_store == Path("/y/w.duckdb") and cfg.market_store == Path("/x/s.duckdb")


def test_env_file_parsing_and_environment_wins(tmp_path):
    f = tmp_path / ".env"
    f.write_text("# comment\nexport ALPHAPRINT_TELEGRAM_TOKEN='abc:def'\n"
                 "ALPHAPRINT_TELEGRAM_CHAT_ID=\"12345\"\n\nnot a line\n")
    assert read_env_file(f) == {"ALPHAPRINT_TELEGRAM_TOKEN": "abc:def",
                                "ALPHAPRINT_TELEGRAM_CHAT_ID": "12345"}
    env = environment(f, {"ALPHAPRINT_TELEGRAM_CHAT_ID": "999"})
    cfg = DailyConfig.from_env(env)
    assert cfg.telegram_token == "abc:def" and cfg.telegram_chat_id == "999"
    assert read_env_file(tmp_path / "missing") == {}


def test_chunks_respect_the_limit_and_keep_lines():
    text = "".join(f"line {i}\n" for i in range(100))
    parts = chunks(text, limit=50)
    assert all(len(p) <= 50 for p in parts)
    assert "".join(parts) == text
    assert chunks("x" * 120, limit=50) == ["x" * 50, "x" * 50, "x" * 20]


def test_send_message_posts_each_chunk():
    calls = []

    def post(url, data, timeout):
        calls.append((url, data))
        return json.dumps({"ok": True}).encode()

    n = send_message("123:SECRET", "42", "hello\n" * 2000, post=post)
    assert n == len(calls) >= 3
    assert calls[0][0] == "https://api.telegram.org/bot123:SECRET/sendMessage"
    assert b"chat_id=42" in calls[0][1]


def test_http_error_message_never_contains_the_token():
    def post(url, data, timeout):
        raise urllib.error.HTTPError(url, 401, "Unauthorized", {},
                                     BytesIO(b'{"ok":false,"description":"Unauthorized"}'))

    with pytest.raises(TelegramError) as exc:
        send_message("123:SECRET", "42", "hi", post=post)
    assert "SECRET" not in str(exc.value) and "401" in str(exc.value)

    def post_down(url, data, timeout):
        raise urllib.error.URLError(f"cannot reach {url}")

    with pytest.raises(TelegramError) as exc:
        send_message("123:SECRET", "42", "hi", post=post_down)
    assert "SECRET" not in str(exc.value)


def test_rejected_message_raises():
    with pytest.raises(TelegramError):
        send_message("t", "c", "hi", post=lambda u, d, t: b'{"ok": false}')
