"""Monitoring alerts: event coverage, pluggable channels, no execution (P0-5)."""
from __future__ import annotations

import io
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from aeigis.notify import (
    Alert,
    AlertDispatcher,
    AlertEventType,
    AlertSeverity,
    ConsoleChannel,
    MemoryChannel,
    WebhookChannel,
    WebhookConfig,
    make_alert_id,
)

UTC = timezone.utc
NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)


class FakeExecutionPort:
    def __init__(self) -> None:
        self.calls = 0

    def submit(self, *args, **kwargs) -> None:
        self.calls += 1


class FakeChannel:
    def __init__(self, name: str = "fake", *, explode: bool = False) -> None:
        self._name = name
        self.sent: list[Alert] = []
        self._explode = explode

    @property
    def name(self) -> str:
        return self._name

    def send(self, alert: Alert) -> bool:
        if self._explode:
            raise RuntimeError("channel down")
        self.sent.append(alert)
        return True


@pytest.mark.parametrize("event_type", list(AlertEventType))
def test_every_event_type_emits(event_type: AlertEventType) -> None:
    channel = FakeChannel()
    dispatcher = AlertDispatcher([channel])
    alert = dispatcher.notify(
        event_type,
        occurred_at=NOW,
        message=f"{event_type.value} event",
        severity=AlertSeverity.WARNING,
        symbol="EUR/USD",
        data={"ref": "bundle-1"},
    )
    assert alert.event_type is event_type
    assert alert.is_execution_confirmation is False
    assert channel.sent == [alert]


def test_channels_are_pluggable_and_failures_are_isolated() -> None:
    first = FakeChannel("first")
    broken = FakeChannel("broken", explode=True)
    second = FakeChannel("second")
    dispatcher = AlertDispatcher([first, broken, second])
    results = dispatcher.emit(
        Alert(
            alert_id="a1",
            event_type=AlertEventType.SYSTEM_ERROR,
            severity=AlertSeverity.CRITICAL,
            occurred_at=NOW,
            message="boom",
        )
    )
    assert [r.channel for r in results] == ["first", "broken", "second"]
    assert [r.delivered for r in results] == [True, False, True]
    assert results[1].detail == "RuntimeError"
    assert len(first.sent) == 1 and len(second.sent) == 1


def test_alert_never_confirms_execution() -> None:
    execution = FakeExecutionPort()
    dispatcher = AlertDispatcher([MemoryChannel()])
    alert = dispatcher.notify(
        AlertEventType.TRADE_APPROVED,
        occurred_at=NOW,
        message="approved",
        symbol="EUR/USD",
    )
    assert alert.is_execution_confirmation is False
    assert execution.calls == 0
    with pytest.raises(ValidationError):
        Alert(
            alert_id="bad",
            event_type=AlertEventType.ORDER_EXECUTED,
            occurred_at=NOW,
            message="cannot claim fill",
            is_execution_confirmation=True,
        )


def test_console_channel_writes_deterministic_json_line() -> None:
    stream = io.StringIO()
    dispatcher = AlertDispatcher([ConsoleChannel(stream=stream)])
    dispatcher.notify(
        AlertEventType.STALE_DATA,
        occurred_at=NOW,
        message="stale",
        symbol="EUR/USD",
    )
    line = stream.getvalue().strip()
    assert '"event_type":"STALE_DATA"' in line
    assert '"symbol":"EUR/USD"' in line


def test_webhook_is_disabled_by_default_and_never_does_network_io() -> None:
    calls: list[tuple[str, dict]] = []
    disabled = WebhookChannel(WebhookConfig(), transport=lambda u, p: calls.append((u, p)))
    assert disabled.enabled is False
    assert disabled.send(
        Alert(
            alert_id="x",
            event_type=AlertEventType.DISCONNECT,
            occurred_at=NOW,
            message="down",
        )
    ) is False
    assert calls == []


def test_webhook_guarded_transport_and_error_containment() -> None:
    calls: list[tuple[str, dict]] = []
    channel = WebhookChannel(
        WebhookConfig(url="https://example.invalid/hook", enabled=True),
        transport=lambda url, payload: calls.append((url, payload)),
    )
    assert channel.send(
        Alert(
            alert_id="x",
            event_type=AlertEventType.DISCONNECT,
            occurred_at=NOW,
            message="down",
        )
    ) is True
    assert calls and calls[0][0] == "https://example.invalid/hook"

    def boom(url: str, payload: dict) -> None:
        raise RuntimeError("network")

    failing = WebhookChannel(
        WebhookConfig(url="https://example.invalid/hook", enabled=True),
        transport=boom,
    )
    assert failing.send(
        Alert(
            alert_id="y",
            event_type=AlertEventType.DISCONNECT,
            occurred_at=NOW,
            message="down",
        )
    ) is False


def test_alert_id_is_deterministic() -> None:
    first = make_alert_id(
        event_type=AlertEventType.DRAWDOWN,
        occurred_at=NOW,
        message="dd",
        symbol="EUR/USD",
        data={"pct": "21"},
    )
    second = make_alert_id(
        event_type=AlertEventType.DRAWDOWN,
        occurred_at=NOW,
        message="dd",
        symbol="EUR/USD",
        data={"pct": "21"},
    )
    assert first == second
