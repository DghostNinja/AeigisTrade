"""Immutable records written by the continuous evidence accumulator."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional

TRADE = "TRADE"
NO_TRADE = "NO_TRADE"
REJECTED = "REJECTED"
DECISIONS = (TRADE, NO_TRADE, REJECTED)


@dataclass(frozen=True)
class Evaluation:
    """One symbol evaluation at one closed entry-timeframe candle close.

    ``decision`` is one of ``TRADE`` / ``NO_TRADE`` / ``REJECTED``. Proposed
    levels are populated whenever a valid, confirmed setup produced a
    proposal, even if the risk engine then rejected it.
    """

    as_of: datetime
    symbol: str
    timeframe: str
    bias: Optional[str]
    trend: Optional[str]
    setup_found: bool
    setup_id: Optional[str]
    decision: str
    reason: str
    entry_price: Optional[Decimal] = None
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    size: Optional[Decimal] = None
    risk_amount: Optional[Decimal] = None
    planned_r: Optional[Decimal] = None
    proposal_id: Optional[str] = None
    decision_id: Optional[str] = None

    def __post_init__(self) -> None:
        if self.decision not in DECISIONS:
            raise ValueError(f"invalid decision {self.decision!r}")


@dataclass(frozen=True)
class SymbolResult:
    """Outcome of one symbol's scan in one cycle."""

    symbol: str
    status: str
    detail: str = ""
    evaluations: int = 0
    opened: int = 0
    closed: int = 0
    decision: Optional[str] = None
