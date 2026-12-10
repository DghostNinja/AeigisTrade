"""Monitoring and alerts (Phase 9, P0-5; PROJECT_SPEC §11).

Alerts are distinct from execution confirmations. See ``aeigis.notify.models``.
"""
from aeigis.notify.channels import (
    Channel,
    ConsoleChannel,
    MemoryChannel,
    WebhookChannel,
    WebhookConfig,
    WebhookTransport,
)
from aeigis.notify.dispatcher import AlertDispatcher
from aeigis.notify.models import (
    Alert,
    AlertEventType,
    AlertSeverity,
    DeliveryResult,
    make_alert_id,
)

__all__ = [
    "Alert",
    "AlertDispatcher",
    "AlertEventType",
    "AlertSeverity",
    "Channel",
    "ConsoleChannel",
    "DeliveryResult",
    "MemoryChannel",
    "WebhookChannel",
    "WebhookConfig",
    "WebhookTransport",
    "make_alert_id",
]
