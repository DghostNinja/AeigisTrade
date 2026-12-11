"""Independent deterministic risk engine (Phase 4).

No LLM, no SMC, no clock, no network, no randomness. Call ``evaluate`` (or its
alias ``decide``) with explicit inputs and a frozen ``RiskConfig``.
"""
from aeigis.risk.config import RiskConfig, SessionWindow
from aeigis.risk.engine import decide, evaluate
from aeigis.risk.enums import CheckSeverity, RiskOutcome
from aeigis.risk.hashing import canonical_json, stable_hash
from aeigis.risk.news import (
    NewsEvent,
    NewsRiskResult,
    impact_rank,
    instrument_currencies,
    news_risk,
    normalize_impact,
)
from aeigis.risk.models import (
    ExposureSnapshot,
    RiskCheck,
    RiskCosts,
    RiskDecision,
    RiskRequest,
    TradeOutcome,
)

__all__ = [
    "CheckSeverity",
    "ExposureSnapshot",
    "NewsEvent",
    "NewsRiskResult",
    "RiskCheck",
    "RiskConfig",
    "RiskCosts",
    "RiskDecision",
    "RiskOutcome",
    "RiskRequest",
    "SessionWindow",
    "TradeOutcome",
    "canonical_json",
    "decide",
    "evaluate",
    "impact_rank",
    "instrument_currencies",
    "news_risk",
    "normalize_impact",
    "stable_hash",
]
