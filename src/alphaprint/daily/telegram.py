"""Send the summary through the Telegram Bot API (`sendMessage`), as plain text.

The token is part of the request URL, so it never appears in errors or logs from here."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable

API = "https://api.telegram.org/bot{token}/sendMessage"
LIMIT = 4000  # Telegram caps a message at 4096 characters

Post = Callable[[str, bytes, float], bytes]


class TelegramError(RuntimeError):
    pass


def _post(url: str, data: bytes, timeout: float) -> bytes:
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def chunks(text: str, limit: int = LIMIT) -> list[str]:
    """Split on line breaks into pieces of at most `limit` characters."""
    out: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            if current:
                out.append(current)
                current = ""
            out.append(line[:limit])
            line = line[limit:]
        if len(current) + len(line) > limit:
            out.append(current)
            current = ""
        current += line
    if current.strip():
        out.append(current)
    return out


def send_message(token: str, chat_id: str, text: str, post: Post = _post,
                 timeout: float = 20.0) -> int:
    """Send `text` (split if long); returns the number of messages sent."""
    url = API.format(token=token)
    parts = chunks(text)
    for part in parts:
        data = urllib.parse.urlencode({"chat_id": chat_id, "text": part,
                                       "disable_web_page_preview": "true"}).encode()
        try:
            body = post(url, data, timeout)
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = json.loads(exc.read() or b"{}").get("description", "")
            except (ValueError, OSError):
                pass
            raise TelegramError(f"HTTP {exc.code} {detail}".strip()) from None
        except (urllib.error.URLError, OSError) as exc:
            reason = str(getattr(exc, "reason", exc)).replace(token, "<token>")
            raise TelegramError(f"network error: {reason}") from None
        try:
            ok = json.loads(body or b"{}").get("ok", False)
        except ValueError:
            ok = False
        if not ok:
            raise TelegramError("Telegram did not accept the message")
    return len(parts)
