"""Enumerations for the deterministic SMC engine (Phase 3)."""
from __future__ import annotations

from enum import Enum


class SwingKind(str, Enum):
    HIGH = "HIGH"
    LOW = "LOW"


class StructureKind(str, Enum):
    BOS = "BOS"
    CHOCH = "CHoCH"


class Direction(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"

    @property
    def opposite(self) -> "Direction":
        return Direction.BEARISH if self is Direction.BULLISH else Direction.BULLISH


class Trend(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    RANGING = "RANGING"


class Bias(str, Enum):
    BULLISH = "BULLISH"
    BEARISH = "BEARISH"
    NEUTRAL = "NEUTRAL"


class OBStatus(str, Enum):
    FRESH = "FRESH"
    PARTIALLY_MITIGATED = "PARTIALLY_MITIGATED"
    FULLY_MITIGATED = "FULLY_MITIGATED"
    INVALIDATED = "INVALIDATED"


class OBDefinition(str, Enum):
    """How an order block's price bounds are derived from its candle."""

    WICK = "WICK"
    BODY = "BODY"


class MitigationRule(str, Enum):
    """Which candle field is used to measure order-block penetration."""

    WICK = "WICK"
    CLOSE = "CLOSE"


class PremiumDiscount(str, Enum):
    PREMIUM = "PREMIUM"
    DISCOUNT = "DISCOUNT"
    EQUILIBRIUM = "EQUILIBRIUM"


class ConflictKind(str, Enum):
    BIAS_SETUP_STRUCTURE = "BIAS_SETUP_STRUCTURE"
    BIAS_SETUP = "BIAS_SETUP"
    SETUP_CONFIRMATION = "SETUP_CONFIRMATION"
