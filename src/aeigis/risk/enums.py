"""Risk decision enums (Phase 4)."""
from __future__ import annotations

from enum import Enum


class RiskOutcome(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class CheckSeverity(str, Enum):
    BLOCK = "BLOCK"
    WARN = "WARN"
