"""Telegram notification: payload, timeouts, dry run, token redaction."""
from __future__ import annotations

import io
import logging

import pytest

import aeigis.analyst.notify as notify_module
from aeigis.analyst.notify import (
    DryRunNotifier,
    NotificationResult,
    TelegramNotifier,
)

TOKEN = "123456:super-secret-token"
CHAT = "98765"
TEXT = "<b>EUR/USD BULLISH</b>\nentry 1.107"


class FakeResponse:
    def __init__(self, payload: dict, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self) -> dict:
        return self._payload


def test_telegram_payload_and_posts_to_bot_api(monkeypatch, caplog) -> None:
    calls: list[tuple[str, dict, float]] = []

    def fake_post(url, *, json, timeout):
        calls.append((url, json, timeout))
        return FakeResponse({"ok": True, "result": {"message_id": 1}})

    monkeypatch.setattr(notify_module.httpx, "post", fake_post)
    notifier = TelegramNotifier(TOKEN, CHAT, timeout_seconds=7.5)
    with caplog.at_level(logging.WARNING):
        result = notifier.send(TEXT)

    assert result == NotificationResult("telegram", True, "sent")
    assert len(calls) == 1
    url, payload, timeout = calls[0]
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert timeout == 7.5
    assert payload == {
        "chat_id": CHAT,
        "text": TEXT,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    assert TOKEN not in caplog.text
    assert TOKEN not in repr(notifier)


def test_transport_failure_is_contained_and_token_not_logged(
    monkeypatch, caplog
) -> None:
    def failing_post(url, *, json, timeout):
        raise RuntimeError(f"cannot reach {url} token={TOKEN}")

    monkeypatch.setattr(notify_module.httpx, "post", failing_post)
    notifier = TelegramNotifier(TOKEN, CHAT)
    with caplog.at_level(logging.WARNING):
        result = notifier.send(TEXT)

    assert result.delivered is False
    assert result.detail == "transport error"
    assert TOKEN not in caplog.text


def test_api_rejection_returns_not_delivered(monkeypatch, caplog) -> None:
    monkeypatch.setattr(
        notify_module.httpx,
        "post",
        lambda url, *, json, timeout: FakeResponse(
            {"ok": False, "description": "chat not found"}, status_code=400
        ),
    )
    notifier = TelegramNotifier(TOKEN, CHAT)
    with caplog.at_level(logging.WARNING):
        result = notifier.send(TEXT)
    assert result.delivered is False
    assert "chat not found" in result.detail
    assert TOKEN not in caplog.text


def test_missing_configuration_never_posts(monkeypatch) -> None:
    def explode(*args, **kwargs):
        raise AssertionError("network must not be used")

    monkeypatch.setattr(notify_module.httpx, "post", explode)
    result = TelegramNotifier(None, None).send(TEXT)
    assert result.delivered is False
    assert result.detail == "not configured"


def test_dry_run_prints_instead_of_sending(monkeypatch) -> None:
    def explode(*args, **kwargs):
        raise AssertionError("network must not be used")

    monkeypatch.setattr(notify_module.httpx, "post", explode)
    stream = io.StringIO()
    result = DryRunNotifier(stream=stream).send(TEXT)
    assert result.delivered is True
    assert result.channel == "dry-run"
    assert TEXT in stream.getvalue()


def test_injected_transport_is_used() -> None:
    calls: list[tuple[str, dict]] = []

    def transport(url, payload):
        calls.append((url, payload))
        return FakeResponse({"ok": True})

    result = TelegramNotifier(TOKEN, CHAT, transport=transport).send(TEXT)
    assert result.delivered is True
    assert calls[0][0].endswith("/sendMessage")
    assert calls[0][1]["parse_mode"] == "HTML"
