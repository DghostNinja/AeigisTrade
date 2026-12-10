"""Typed monitoring alerts (Phase 9, P0-5; PROJECT_SPEC §11).

An ``Alert`` is a *notification*, not an execution confirmation. The
``is_execution_confirmation`` field is a frozen literal ``False`` so no alert
can ever be constructed as a fill confirmation. Execution truth only comes from
an ``ExecutionReceipt`` produced by the execution layer (not built in this
credential-independent phase).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.timestamps import ensure_utc, parse_iso_utc


class AlertEventType(str, Enum):
    # Market / operations (spec §11)
    STALE_DATA = "STALE_DATA"
    DISCONNECT = "DISCONNECT"
    DAILY_LOSS_LIMIT = "DAILY_LOSS_LIMIT"
    DRAWDOWN = "DRAWDOWN"
    UNEXPECTED_POSITION = "UNEXPECTED_POSITION"
    TRADE_REJECTED = "TRADE_REJECTED"
    SL_HIT = "SL_HIT"
    TP_HIT = "TP_HIT"
    SYSTEM_ERROR = "SYSTEM_ERROR"
    # Setup / approval flow
    SETUP_FOUND = "SETUP_FOUND"
    TRADE_PROPOSED = "TRADE_PROPOSED"
    APPROVAL_REQUIRED = "APPROVAL_REQUIRED"
    TRADE_APPROVED = "TRADE_APPROVED"
    # Informational; still never a fill confirmation
    ORDER_EXECUTED = "ORDER_EXECUTED"
    DAILY_SUMMARY = "DAILY_SUMMARY"
    WEEKLY_REPORT = "WEEKLY_REPORT"


class AlertSeverity(str, Enum):
    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Alert(_FrozenModel):
    alert_id: str
    event_type: AlertEventType
    severity: AlertSeverity = AlertSeverity.INFO
    occurred_at: datetime
    message: str
    symbol: Optional[str] = None
    source: str = "aeigis"
    data: dict[str, Any] = Field(default_factory=dict)
    is_execution_confirmation: Literal[False] = False

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        if isinstance(value, str):
            return parse_iso_utc(value)
        return ensure_utc(value)  # type: ignore[arg-type]

    @field_validator("alert_id", "message")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("alert_id and message must not be empty")
        return text

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


class DeliveryResult(_FrozenModel):
    channel: str
    delivered: bool
    detail: str = ""


def make_alert_id(
    *,
    event_type: AlertEventType,
    occurred_at: datetime,
    message: str,
    symbol: Optional[str] = None,
    data: Optional[dict[str, Any]] = None,
) -> str:
    """Deterministic alert id (no clock, no randomness)."""
    payload = {
        "event_type": event_type.value,
        "occurred_at": ensure_utc(occurred_at).isoformat(),
        "message": message,
        "symbol": symbol,
        "data": data or {},
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
