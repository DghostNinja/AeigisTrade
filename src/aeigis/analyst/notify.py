"""Telegram Bot API delivery for analyst plans.

Only ``httpx`` is used. The bot token is never written to logs, exception
messages or ``repr``. Transport failures are contained so a notification outage
never crashes the monitoring loop.
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass
from typing import Any, Callable, Optional, Protocol, TextIO

import httpx


@dataclass(frozen=True)
class NotificationResult:
    channel: str
    delivered: bool
    detail: str = ""


class Notifier(Protocol):
    @property
    def name(self) -> str: ...

    def send(self, text: str) -> NotificationResult: ...


class NullNotifier:
    """Explicitly discard notifications while still running the pipeline."""

    name = "none"

    def send(self, text: str) -> NotificationResult:
        return NotificationResult(
            channel=self.name, delivered=False, detail="sending disabled"
        )


class DryRunNotifier:
    """Print the formatted message to a stream instead of sending it."""

    name = "dry-run"

    def __init__(self, stream: Optional[TextIO] = None) -> None:
        self._stream = stream

    def send(self, text: str) -> NotificationResult:
        stream = self._stream if self._stream is not None else sys.stdout
        stream.write(text + "\n")
        flush = getattr(stream, "flush", None)
        if callable(flush):
            flush()
        return NotificationResult(
            channel=self.name, delivered=True, detail="printed (dry run)"
        )


class TelegramNotifier:
    """POST one HTML message to the Telegram Bot API."""

    name = "telegram"

    def __init__(
        self,
        token: Optional[str],
        chat_id: Optional[str],
        *,
        timeout_seconds: float = 10.0,
        transport: Optional[Callable[[str, dict[str, Any]], Any]] = None,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self._token = token or ""
        self._chat_id = chat_id or ""
        self._timeout = float(timeout_seconds)
        self._transport = transport
        self._logger = logger or logging.getLogger(__name__)

    def __repr__(self) -> str:
        return (
            f"TelegramNotifier(chat_id={self._chat_id!r}, token='***', "
            f"configured={self.configured})"
        )

    @property
    def configured(self) -> bool:
        return bool(self._token and self._chat_id)

    def _url(self) -> str:
        return f"https://api.telegram.org/bot{self._token}/sendMessage"

    def build_payload(self, text: str) -> dict[str, Any]:
        return {
            "chat_id": self._chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        }

    def send(self, text: str) -> NotificationResult:
        if not self.configured:
            self._logger.warning(
                "telegram not configured (TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID)"
            )
            return NotificationResult(
                channel=self.name, delivered=False, detail="not configured"
            )
        payload = self.build_payload(text)
        try:
            if self._transport is not None:
                response = self._transport(self._url(), payload)
            else:
                response = httpx.post(
                    self._url(), json=payload, timeout=self._timeout
                )
        except Exception as exc:  # noqa: BLE001 - delivery must not crash the loop
            # Exception text can contain the request URL, which includes the
            # token. Log the type only.
            self._logger.warning(
                "telegram send failed (%s); token redacted",
                type(exc).__name__,
            )
            return NotificationResult(
                channel=self.name, delivered=False, detail="transport error"
            )

        status = getattr(response, "status_code", None)
        try:
            body = response.json()
        except Exception:  # noqa: BLE001 - non-JSON error page
            body = {}
        ok = bool(body.get("ok")) if isinstance(body, dict) and body else (
            status is not None and 200 <= int(status) < 300
        )
        if not ok:
            description = None
            if isinstance(body, dict):
                description = body.get("description")
            detail = (
                f"api error: {description}"
                if description
                else "delivery rejected"
            )
            if self._token:
                detail = detail.replace(self._token, "***")
            self._logger.warning("telegram delivery rejected: %s", detail)
            return NotificationResult(
                channel=self.name, delivered=False, detail=detail
            )
        return NotificationResult(
            channel=self.name, delivered=True, detail="sent"
        )


def send_telegram(
    token: Optional[str],
    chat_id: Optional[str],
    text: str,
    *,
    timeout_seconds: float = 10.0,
    logger: Optional[logging.Logger] = None,
) -> NotificationResult:
    """Convenience wrapper for a single Bot API message."""
    return TelegramNotifier(
        token,
        chat_id,
        timeout_seconds=timeout_seconds,
        logger=logger,
    ).send(text)
