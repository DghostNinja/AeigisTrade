"""Pluggable alert channels (Phase 9, P0-5).

Channels are deliberately dumb delivery sinks. None of them can place, modify
or confirm an order. The webhook channel is guarded: it is disabled by default,
performs no network I/O unless a transport callable is explicitly injected, and
swallows transport errors so notifications never block trading.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from typing import Callable, Optional, Protocol, TextIO, runtime_checkable

from aeigis.notify.models import Alert

WebhookTransport = Callable[[str, dict], None]


@runtime_checkable
class Channel(Protocol):
    @property
    def name(self) -> str: ...

    def send(self, alert: Alert) -> bool: ...


class ConsoleChannel:
    """Write one deterministic JSON line per alert to a stream or log callable."""

    def __init__(
        self,
        *,
        stream: Optional[TextIO] = None,
        writer: Optional[Callable[[str], None]] = None,
        name: str = "console",
    ) -> None:
        self._stream = stream
        self._writer = writer
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    def _line(self, alert: Alert) -> str:
        return json.dumps(
            alert.as_dict(),
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )

    def send(self, alert: Alert) -> bool:
        line = self._line(alert)
        if self._writer is not None:
            self._writer(line)
            return True
        stream = self._stream if self._stream is not None else sys.stdout
        stream.write(line + "\n")
        flush = getattr(stream, "flush", None)
        if callable(flush):
            flush()
        return True


@dataclass(frozen=True)
class WebhookConfig:
    url: Optional[str] = None
    enabled: bool = False
    timeout_seconds: float = 5.0


class WebhookChannel:
    """Optional webhook delivery. Disabled/guarded by default; no network in tests."""

    def __init__(
        self,
        config: WebhookConfig,
        *,
        transport: Optional[WebhookTransport] = None,
        name: str = "webhook",
    ) -> None:
        self._config = config
        self._transport = transport
        self._name = name

    @property
    def name(self) -> str:
        return self._name

    @property
    def enabled(self) -> bool:
        return bool(self._config.enabled and self._config.url)

    def send(self, alert: Alert) -> bool:
        if not self.enabled:
            return False
        if self._transport is None:
            return False
        payload = {
            "alert": alert.as_dict(),
            "timeout_seconds": self._config.timeout_seconds,
        }
        try:
            self._transport(self._config.url or "", payload)
        except Exception:  # noqa: BLE001 - delivery must never block trading
            return False
        return True


class MemoryChannel:
    """In-memory channel for tests and local inspection."""

    def __init__(self, name: str = "memory") -> None:
        self._name = name
        self.alerts: list[Alert] = []

    @property
    def name(self) -> str:
        return self._name

    def send(self, alert: Alert) -> bool:
        self.alerts.append(alert)
        return True
