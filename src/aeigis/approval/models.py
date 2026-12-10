"""Per-trade approval contracts (Phase 9, P0-2; PROJECT_SPEC §8).

A risk-APPROVED proposal becomes ``PENDING_APPROVAL``. Only an explicit human
``APPROVED`` decision unlocks execution. A risk-REJECTED proposal is recorded
and can never transition to ``APPROVED``.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.timestamps import ensure_utc, parse_iso_utc
from aeigis.modes.models import OperatingMode


class ApprovalStatus(str, Enum):
    PENDING_APPROVAL = "PENDING_APPROVAL"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    RISK_REJECTED = "RISK_REJECTED"
    CANCELLED = "CANCELLED"


class ApprovalAction(str, Enum):
    PROPOSED = "PROPOSED"
    RISK_REJECTED = "RISK_REJECTED"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _decimal(value: object) -> Decimal:
    return Decimal(str(value))


def _to_utc(value: object) -> datetime:
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)  # type: ignore[arg-type]


class TradeProposalInput(_FrozenModel):
    """The caller-supplied trade description to be risk-validated and approved."""

    proposal_id: str
    symbol: str
    venue: Venue
    side: Side
    entry_price: Decimal
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    rationale: tuple[str, ...] = ()
    data_reference: str = ""
    strategy_version: str = ""
    config_hash: str = ""

    @field_validator(
        "entry_price", "stop_loss", "take_profit", mode="before"
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("entry_price", "stop_loss", "take_profit")
    @classmethod
    def _positive(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is not None and value <= Decimal("0"):
            raise ValueError("prices must be > 0")
        return value

    @field_validator("proposal_id", "symbol")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("proposal_id and symbol must not be empty")
        return text


class ApprovalEvent(_FrozenModel):
    event_id: int
    proposal_id: str
    occurred_at: datetime
    action: ApprovalAction
    previous_status: Optional[ApprovalStatus] = None
    new_status: ApprovalStatus
    actor: str
    human_authorized: bool = False
    reason: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)


class ApprovalRecord(_FrozenModel):
    proposal_id: str
    status: ApprovalStatus
    mode: OperatingMode
    symbol: str
    venue: Venue
    side: Side
    entry_price: Decimal
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    volume: Optional[Decimal] = None
    monetary_risk: Optional[Decimal] = None
    rr: Optional[Decimal] = None
    risk_approved: bool
    risk_input_hash: str
    risk_config_hash: str
    risk_verdict: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime
    submitted_by: str
    decided_by: Optional[str] = None
    decided_at: Optional[datetime] = None
    decision_reason: Optional[str] = None
    human_authorized: bool = False
    data_reference: str = ""
    strategy_version: str = ""
    config_hash: str = ""

    @field_validator(
        "entry_price",
        "stop_loss",
        "take_profit",
        "volume",
        "monetary_risk",
        "rr",
        mode="before",
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("created_at", "updated_at", "decided_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> Optional[datetime]:
        return None if value is None else _to_utc(value)

    @property
    def executable(self) -> bool:
        return self.status is ApprovalStatus.APPROVED and self.risk_approved


class ApprovalError(RuntimeError):
    """Base class for approval-workflow failures."""


class ApprovalNotFound(ApprovalError):
    """No proposal exists for the requested id."""


class ProposalConflict(ApprovalError):
    """The same proposal id was registered with different risk inputs."""


class RiskRejectedCannotBeApproved(ApprovalError):
    """A risk-REJECTED proposal can never be approved."""


class HumanApprovalRequired(ApprovalError):
    """An approval/rejection was attempted without an explicit human decision."""


class ApprovalAlreadyDecided(ApprovalError):
    """The proposal is already in a conflicting terminal state."""


class ApprovalCancelled(ApprovalError):
    """The proposal was cancelled."""


class ExecutionNotAuthorized(ApprovalError):
    """Execution was requested for a proposal that is not APPROVED."""


class ApprovalTamperedError(ApprovalError):
    """The persisted approval row does not match its integrity checksum."""
