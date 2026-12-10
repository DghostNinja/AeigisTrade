"""Operating-mode contracts (Phase 9, P0-2; PROJECT_SPEC §8).

LIVE is disabled by default. Escalation to LIVE requires both an explicit
configuration change (``ModeConfig.live_enabled``) and a recorded human
authorization event. Downgrades are always allowed.
"""
from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.timestamps import ensure_utc, parse_iso_utc


class OperatingMode(str, Enum):
    RESEARCH = "RESEARCH"
    PAPER = "PAPER"
    LIVE = "LIVE"


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _to_utc(value: object) -> datetime:
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)  # type: ignore[arg-type]


class ModeConfig(_FrozenModel):
    """Explicit, caller-supplied mode policy. LIVE is off unless configured."""

    live_enabled: bool = False
    require_live_human_authorization: bool = True
    require_per_trade_approval: bool = True

    @property
    def config_reference(self) -> str:
        return (
            f"live_enabled={self.live_enabled};"
            f"live_human_auth={self.require_live_human_authorization};"
            f"per_trade_approval={self.require_per_trade_approval}"
        )


class ModeEvent(_FrozenModel):
    event_id: int
    state_key: str
    occurred_at: datetime
    actor: str
    reason: str
    from_mode: OperatingMode
    to_mode: OperatingMode
    human_authorized: bool = False
    config_reference: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)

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


class ModeStatus(_FrozenModel):
    state_key: str
    mode: OperatingMode
    live_enabled_by_config: bool
    live_authorized: bool
    per_trade_approval_required: bool
    last_event: Optional[ModeEvent] = None
    live_authorization: Optional[ModeEvent] = None


class ModeError(RuntimeError):
    """Base class for operating-mode failures."""


class LiveModeDisabled(ModeError):
    """LIVE was requested while the explicit config flag is disabled."""


class LiveAuthorizationRequired(ModeError):
    """LIVE was requested without a recorded human authorization."""


class ModeTransitionDenied(ModeError):
    """A mode transition was denied."""


class ModeAuthorization(ModeError):
    """Alias kept for callers that treat a denied authorization as an error."""
