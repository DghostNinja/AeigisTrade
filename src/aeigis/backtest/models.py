"""Result models for the Phase 5 backtester.

Money values are ``Decimal``; ratios are ``float``. Results use tuples so a
backtest is immutable and hashable for determinism/golden tests.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from aeigis.contracts.enums import Side, Timeframe, Venue


@dataclass(frozen=True)
class Fill:
    time: datetime
    price: Decimal
    volume: Decimal
    commission: Decimal
    slippage: Decimal = Decimal("0")
    spread: Decimal = Decimal("0")


@dataclass
class OpenTrade:
    trade_id: str
    proposal_id: str
    setup_id: str
    symbol: str
    venue: Venue
    side: Side
    setup_timeframe: Timeframe
    volume: Decimal
    entry_price: Decimal
    raw_entry_price: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    entry_time: datetime
    entry_commission: Decimal
    risk_amount: Decimal
    equity_at_entry: Decimal
    session: str
    regime: str
    spread: Decimal
    slippage: Decimal
    initial_stop_loss: Optional[Decimal] = None
    breakeven_armed: bool = False


@dataclass(frozen=True)
class ClosedTrade:
    trade_id: str
    proposal_id: str
    setup_id: str
    symbol: str
    venue: Venue
    side: Side
    setup_timeframe: Timeframe
    volume: Decimal
    entry_price: Decimal
    raw_entry_price: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    entry_time: datetime
    exit_time: datetime
    exit_price: Decimal
    raw_exit_price: Decimal
    exit_reason: str
    gap_fill: bool
    entry_commission: Decimal
    exit_commission: Decimal
    gross_pnl: Decimal
    net_pnl: Decimal
    risk_amount: Decimal
    r_multiple: Optional[float]
    equity_at_entry: Decimal
    session: str
    regime: str
    spread: Decimal
    slippage: Decimal
    spread_slippage_cost: Decimal
    swap_cost: Decimal = Decimal("0")

    @property
    def is_win(self) -> bool:
        return self.net_pnl > 0

    @property
    def is_loss(self) -> bool:
        return self.net_pnl < 0

    @property
    def net_pnl_before_swap(self) -> Decimal:
        """Net P&L before swap/funding; net_pnl already includes swap."""
        return self.net_pnl + self.swap_cost

    @property
    def net_after_swap(self) -> Decimal:
        """Explicit alias for net P&L including swap/funding."""
        return self.net_pnl


@dataclass(frozen=True)
class RejectedProposal:
    proposal_id: str
    symbol: str
    side: Side
    setup_timeframe: Timeframe
    time: datetime
    entry_price: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    requested_volume: Optional[Decimal]
    reasons: tuple[str, ...]
    failed_checks: tuple[str, ...]


@dataclass(frozen=True)
class EquityPoint:
    time: datetime
    balance: Decimal
    equity: Decimal
    open_positions: int
    realized_pnl: Decimal
    drawdown_pct: float


@dataclass(frozen=True)
class BacktestResult:
    initial_balance: Decimal
    final_balance: Decimal
    final_equity: Decimal
    config_hash: str
    dataset_ref: str
    data_start: datetime
    data_end: datetime
    trades: tuple[ClosedTrade, ...]
    rejected: tuple[RejectedProposal, ...]
    equity_curve: tuple[EquityPoint, ...]
    metadata: dict[str, Any] = field(default_factory=dict)
