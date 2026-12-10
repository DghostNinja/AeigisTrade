"""Durable server-owned risk state and hydration (Phase 9, P0-4).

The deterministic engine in ``aeigis.risk`` is unchanged. This package owns the
SQLite ``risk_state`` tables, the persistent one-way kill switch, and the
builder that hydrates a ``RiskRequest`` from server sources rather than from a
caller.
"""
from aeigis.riskstate.fakes import (
    StaticAccountSource,
    StaticMarketSource,
    StaticSymbolSpecSource,
)
from aeigis.riskstate.hydration import (
    AccountSource,
    ExecutionAssumptions,
    HydrationError,
    MarketDataSource,
    MarketDataStatus,
    RiskContext,
    RiskInputBuilder,
    SymbolSpecSource,
    TradeIntent,
    evaluate_context,
)
from aeigis.riskstate.models import (
    KillSwitchAction,
    KillSwitchEvent,
    KillSwitchStatus,
    RiskStateSnapshot,
    SessionCounters,
)
from aeigis.riskstate.store import (
    KillSwitch,
    KillSwitchError,
    KillSwitchNotEngaged,
    KillSwitchResetDenied,
    RiskStateError,
    RiskStateStore,
    RiskStateTamperedError,
)

__all__ = [
    "AccountSource",
    "ExecutionAssumptions",
    "HydrationError",
    "KillSwitch",
    "KillSwitchAction",
    "KillSwitchError",
    "KillSwitchEvent",
    "KillSwitchNotEngaged",
    "KillSwitchResetDenied",
    "KillSwitchStatus",
    "MarketDataSource",
    "MarketDataStatus",
    "RiskContext",
    "RiskInputBuilder",
    "RiskStateError",
    "RiskStateSnapshot",
    "RiskStateStore",
    "RiskStateTamperedError",
    "SessionCounters",
    "StaticAccountSource",
    "StaticMarketSource",
    "StaticSymbolSpecSource",
    "SymbolSpecSource",
    "TradeIntent",
    "evaluate_context",
]
