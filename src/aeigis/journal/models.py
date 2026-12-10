"""Journal, decision-trace and audit models (Phase 9, P0-6; spec §10, §14.10)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.timestamps import ensure_utc, parse_iso_utc


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _decimal(value: object) -> Decimal:
    return Decimal(str(value))


def _to_utc(value: object):
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)  # type: ignore[arg-type]


class JournalEntry(_FrozenModel):
    """One journal row. Every row is traceable to data, strategy/config, risk."""

    entry_id: str
    created_at: datetime
    instrument: str
    strategy_version: str
    config_hash: str
    data_reference: str
    decision: str
    proposal_id: Optional[str] = None
    trade_id: Optional[str] = None
    market_type: str = "UNKNOWN"
    mode: str = "RESEARCH"
    classification: str = "RESEARCH"
    h4_bias: Optional[str] = None
    m15_bos: Optional[dict[str, Any]] = None
    ob_high: Optional[Decimal] = None
    ob_low: Optional[Decimal] = None
    ob_status: Optional[str] = None
    m5_confirmation: Optional[str] = None
    entry_price: Optional[Decimal] = None
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    volume: Optional[Decimal] = None
    risk_pct: Optional[Decimal] = None
    rr: Optional[Decimal] = None
    costs: dict[str, Any] = Field(default_factory=dict)
    outcome: Optional[str] = None
    r_multiple: Optional[float] = None
    screenshots: tuple[str, ...] = ()
    reason: str = ""
    risk_verdict: dict[str, Any] = Field(default_factory=dict)
    risk_input_hash: Optional[str] = None
    risk_config_hash: Optional[str] = None
    notion_synced_at: Optional[datetime] = None

    @field_validator(
        "ob_high",
        "ob_low",
        "entry_price",
        "stop_loss",
        "take_profit",
        "volume",
        "risk_pct",
        "rr",
        mode="before",
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("created_at", "notion_synced_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> Optional[datetime]:
        return None if value is None else _to_utc(value)

    @field_validator("entry_id", "instrument", "strategy_version", "config_hash",
                     "data_reference", "decision")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("required journal field must not be empty")
        return text


class JournalDecision(_FrozenModel):
    """A decision record that must exist even if no trade is ever opened."""

    decision_id: str
    occurred_at: datetime
    proposal_id: str
    decision: str
    data_reference: str
    strategy_version: str
    config_hash: str
    trade_id: Optional[str] = None
    entry_id: Optional[str] = None
    risk_verdict: dict[str, Any] = Field(default_factory=dict)
    risk_input_hash: Optional[str] = None
    risk_config_hash: Optional[str] = None
    actor: str = "system"
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)

    @field_validator("decision_id", "proposal_id", "decision", "data_reference",
                     "strategy_version", "config_hash")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("required decision field must not be empty")
        return text


class AuditRecord(_FrozenModel):
    ts: datetime
    actor: str
    action: str
    entity: str
    entity_id: str
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("ts", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)

    @field_validator("actor", "action", "entity", "entity_id")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("required audit field must not be empty")
        return text


class AuditEntry(_FrozenModel):
    audit_id: int
    ts: datetime
    actor: str
    action: str
    entity: str
    entity_id: str
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    record_hash: str
