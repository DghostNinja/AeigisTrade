"""Durable risk-state and kill-switch models (Phase 9, P0-4).

These models describe the *server-owned* state that feeds the deterministic
risk engine. A caller never supplies P&L, positions, freshness or the kill
switch: the risk-state store and the hydration ports do.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.account import Position
from aeigis.contracts.timestamps import ensure_utc, parse_iso_utc


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _decimal(value: object) -> Decimal:
    return Decimal(str(value))


def _to_utc(value: object):
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)  # type: ignore[arg-type]


class KillSwitchAction(str, Enum):
    ENGAGE = "ENGAGE"
    RESET = "RESET"


class KillSwitchEvent(_FrozenModel):
    """One append-only kill-switch event. Rows are never updated or deleted."""

    occurred_at: datetime
    action: KillSwitchAction
    actor: str
    reason: str
    human_authorized: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)
    event_id: Optional[int] = None

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)

    @field_validator("actor", "reason")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("actor and reason must not be empty")
        return text


class KillSwitchStatus(_FrozenModel):
    """Authoritative kill-switch state, derived from the append-only log."""

    engaged: bool
    since: Optional[datetime] = None
    engaged_by: Optional[str] = None
    reason: Optional[str] = None
    last_event: Optional[KillSwitchEvent] = None

    @property
    def armed(self) -> bool:
        """Alias used by risk language: an armed switch blocks all trading."""
        return self.engaged


class RiskStateSnapshot(_FrozenModel):
    """Durable per-account risk counters and the latest position snapshot."""

    state_key: str
    equity: Decimal
    balance: Decimal
    peak_equity: Decimal
    day_key: str
    realized_pnl_day: Decimal = Decimal("0")
    week_key: str
    realized_pnl_week: Decimal = Decimal("0")
    consecutive_losses: int = 0
    previous_trade_volume: Optional[Decimal] = None
    previous_trade_risk: Optional[Decimal] = None
    open_positions: tuple[Position, ...] = ()
    as_of: datetime
    updated_at: datetime

    @field_validator(
        "equity",
        "balance",
        "peak_equity",
        "realized_pnl_day",
        "realized_pnl_week",
        "previous_trade_volume",
        "previous_trade_risk",
        mode="before",
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("consecutive_losses")
    @classmethod
    def _non_negative(cls, value: int) -> int:
        if value < 0:
            raise ValueError("consecutive_losses must be >= 0")
        return value

    @field_validator("as_of", "updated_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)

    @property
    def drawdown_from_peak(self) -> Decimal:
        if self.peak_equity <= 0:
            return Decimal("0")
        return (self.peak_equity - self.equity) / self.peak_equity * Decimal("100")


class SessionCounters(_FrozenModel):
    state_key: str
    session_id: str
    proposals: int = 0
    approved: int = 0
    rejected: int = 0
    trades: int = 0
    wins: int = 0
    losses: int = 0
    updated_at: Optional[datetime] = None

    @field_validator("updated_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> Optional[datetime]:
        return None if value is None else _to_utc(value)
