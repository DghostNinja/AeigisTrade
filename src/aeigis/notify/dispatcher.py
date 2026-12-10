"""Alert dispatcher (Phase 9, P0-5).

The dispatcher only fans an ``Alert`` out to channels. It has no execution
dependency and cannot turn a notification into a fill confirmation. Channel
failures are captured per-channel so one broken channel never blocks the rest.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional, Sequence

from aeigis.notify.channels import Channel
from aeigis.notify.models import (
    Alert,
    AlertEventType,
    AlertSeverity,
    DeliveryResult,
    make_alert_id,
)


class AlertDispatcher:
    def __init__(self, channels: Sequence[Channel]) -> None:
        self._channels = tuple(channels)

    @property
    def channels(self) -> tuple[Channel, ...]:
        return self._channels

    def emit(self, alert: Alert) -> tuple[DeliveryResult, ...]:
        results: list[DeliveryResult] = []
        for channel in self._channels:
            try:
                delivered = bool(channel.send(alert))
            except Exception as exc:  # noqa: BLE001 - isolate channel failures
                results.append(
                    DeliveryResult(
                        channel=getattr(channel, "name", type(channel).__name__),
                        delivered=False,
                        detail=type(exc).__name__,
                    )
                )
                continue
            results.append(
                DeliveryResult(
                    channel=getattr(channel, "name", type(channel).__name__),
                    delivered=delivered,
                    detail="" if delivered else "channel declined delivery",
                )
            )
        return tuple(results)

    def notify(
        self,
        event_type: AlertEventType,
        *,
        occurred_at: datetime,
        message: str,
        severity: AlertSeverity = AlertSeverity.INFO,
        symbol: Optional[str] = None,
        source: str = "aeigis",
        data: Optional[dict[str, Any]] = None,
        alert_id: Optional[str] = None,
    ) -> Alert:
        resolved_data = data or {}
        alert = Alert(
            alert_id=alert_id
            or make_alert_id(
                event_type=event_type,
                occurred_at=occurred_at,
                message=message,
                symbol=symbol,
                data=resolved_data,
            ),
            event_type=event_type,
            severity=severity,
            occurred_at=occurred_at,
            message=message,
            symbol=symbol,
            source=source,
            data=resolved_data,
        )
        self.emit(alert)
        return alert
