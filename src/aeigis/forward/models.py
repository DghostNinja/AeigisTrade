"""Immutable records produced by the Phase 7 paper-trading engine."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from aeigis.backtest.models import ClosedTrade, EquityPoint, OpenTrade
from aeigis.contracts.enums import Side, Timeframe, Venue


@dataclass(frozen=True)
class EvaluationRecord:
    """One per-symbol evaluation at one closed entry-timeframe candle close.

    This is the audit trail of *everything* the production pipeline saw,
    including setups that never confirmed. It is deliberately separate from the
    ``signals`` ledger, which only contains actionable confirmed entries.
    """

    as_of: datetime
    symbol: str
    bias: Optional[str]
    trend: Optional[str]
    setup_id: Optional[str]
    setup_valid: Optional[bool]
    entry_confirmed: bool
    reached_zone: bool
    rejection_ok: bool
    spread_ok: Optional[bool]
    volatility_ok: Optional[bool]
    reasons: tuple[str, ...]
    proposal_id: Optional[str]


@dataclass(frozen=True)
class SignalRecord:
    """A confirmed, actionable setup that the production engine proposed."""

    signal_id: str
    as_of: datetime
    symbol: str
    venue: Venue
    side: Side
    setup_id: str
    setup_timeframe: Timeframe
    direction: str
    bias: str
    entry_price: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    ob_low: Decimal
    ob_high: Decimal
    reward_multiple: Decimal
    rationale: tuple[str, ...]
    proposal_id: str


@dataclass(frozen=True)
class DecisionRecord:
    """The production risk engine's verdict for a signal."""

    decision_id: str
    as_of: datetime
    symbol: str
    side: Side
    proposal_id: str
    approved: bool
    outcome: str
    final_volume: Optional[Decimal]
    monetary_risk: Optional[Decimal]
    effective_rr: Optional[Decimal]
    failed_checks: tuple[str, ...]
    reasons: tuple[str, ...]
    checks: tuple[dict[str, Any], ...]
    total_cost: Decimal
    input_hash: str
    config_hash: str


@dataclass(frozen=True)
class MissedRecord:
    """A confirmed opportunity (or near miss) that did not become a paper fill."""

    as_of: datetime
    symbol: str
    setup_id: Optional[str]
    proposal_id: Optional[str]
    decision_id: Optional[str]
    side: Optional[Side]
    entry_price: Optional[Decimal]
    stop_loss: Optional[Decimal]
    take_profit: Optional[Decimal]
    reason_code: str
    detail: str


@dataclass(frozen=True)
class PerformanceSnapshot:
    """Running performance at a point in the paper session."""

    session_id: Optional[str]
    as_of: Optional[datetime]
    initial_balance: Decimal
    balance: Decimal
    equity: Decimal
    open_positions: int
    realized_pnl: Decimal
    unrealized_pnl: Decimal
    total_trades: int
    wins: int
    losses: int
    breakeven: int
    win_rate: Optional[float]
    profit_factor: Optional[float]
    net_pnl: Decimal
    expectancy: Optional[Decimal]
    avg_r: Optional[float]
    max_drawdown: Decimal
    max_drawdown_pct: float
    net_return_pct: Optional[float]
    total_costs: Decimal


@dataclass(frozen=True)
class ForwardResult:
    """Complete immutable output of a deterministic paper session."""

    session_id: str
    config_hash: str
    data_start: datetime
    data_end: datetime
    trades: tuple[ClosedTrade, ...]
    open_trades: tuple[OpenTrade, ...]
    signals: tuple[SignalRecord, ...]
    decisions: tuple[DecisionRecord, ...]
    missed: tuple[MissedRecord, ...]
    evaluations: tuple[EvaluationRecord, ...]
    equity_curve: tuple[EquityPoint, ...]
    snapshot: PerformanceSnapshot
    metadata: dict[str, Any] = field(default_factory=dict)
