"""Risk engine inputs and structured decisions (Phase 4).

All values that influence a decision are explicit. The engine reads no clock,
no network, no random source and no SMC output.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.account import Position
from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.market import SymbolSpec
from aeigis.contracts.timestamps import ensure_utc
from aeigis.risk.enums import CheckSeverity, RiskOutcome
from aeigis.risk.news import NewsEvent


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TradeOutcome(_FrozenModel):
    won: bool
    pnl: Decimal = Decimal("0")
    closed_at: Optional[datetime] = None

    @field_validator("pnl", mode="before")
    @classmethod
    def _decimal(cls, value: object) -> Decimal:
        return Decimal(str(value))

    @field_validator("closed_at")
    @classmethod
    def _closed_at_utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(value) if value is not None else None


class RiskRequest(_FrozenModel):
    symbol: str
    venue: Venue
    side: Side
    entry_price: Decimal
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    spec: SymbolSpec
    equity: Decimal
    balance: Decimal
    free_margin: Optional[Decimal] = None
    account_leverage: Optional[Decimal] = None
    open_positions: tuple[Position, ...] = ()
    realized_pnl_today: Decimal = Decimal("0")
    realized_pnl_week: Decimal = Decimal("0")
    peak_equity: Optional[Decimal] = None
    recent_outcomes: tuple[TradeOutcome, ...] = ()
    previous_trade_volume: Optional[Decimal] = None
    previous_trade_risk: Optional[Decimal] = None
    previous_trade_symbol: Optional[str] = None
    existing_exposure: Optional[Decimal] = None
    spread: Optional[Decimal] = None
    commission_per_lot: Optional[Decimal] = None
    slippage_per_side: Decimal = Decimal("0")
    session_time: datetime
    market_data_time: Optional[datetime] = None
    data_complete: bool = True
    kill_switch: bool = False
    news_events: tuple[NewsEvent, ...] = ()

    @field_validator(
        "entry_price",
        "stop_loss",
        "take_profit",
        "equity",
        "balance",
        "free_margin",
        "account_leverage",
        "realized_pnl_today",
        "realized_pnl_week",
        "peak_equity",
        "previous_trade_volume",
        "previous_trade_risk",
        "existing_exposure",
        "spread",
        "commission_per_lot",
        "slippage_per_side",
        mode="before",
    )
    @classmethod
    def _decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else Decimal(str(value))

    @field_validator("symbol")
    @classmethod
    def _symbol_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("symbol must not be empty")
        return value

    @field_validator("entry_price", "equity", "balance", "peak_equity", "previous_trade_volume")
    @classmethod
    def _positive(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is not None and value <= 0:
            raise ValueError(f"value must be > 0, got {value}")
        return value

    @field_validator("stop_loss", "take_profit")
    @classmethod
    def _price_positive(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is not None and value <= 0:
            raise ValueError(f"price must be > 0, got {value}")
        return value

    @field_validator("free_margin", "account_leverage", "previous_trade_risk", "existing_exposure", "spread", "commission_per_lot", "slippage_per_side")
    @classmethod
    def _non_negative(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is not None and value < 0:
            raise ValueError(f"value must be >= 0, got {value}")
        return value

    @field_validator("session_time", "market_data_time")
    @classmethod
    def _utc(cls, value: Optional[datetime]) -> Optional[datetime]:
        return ensure_utc(value) if value is not None else None


class RiskCheck(_FrozenModel):
    check_id: str
    name: str
    passed: bool
    severity: CheckSeverity = CheckSeverity.BLOCK
    detail: str
    observed: Optional[str] = None
    limit: Optional[str] = None


class RiskCosts(_FrozenModel):
    spread_price: Decimal = Decimal("0")
    slippage_price_per_side: Decimal = Decimal("0")
    commission_per_lot: Decimal = Decimal("0")
    spread_cost: Decimal = Decimal("0")
    slippage_cost: Decimal = Decimal("0")
    commission_cost: Decimal = Decimal("0")
    total_cost: Decimal = Decimal("0")


class ExposureSnapshot(_FrozenModel):
    existing: Decimal = Decimal("0")
    proposed: Decimal = Decimal("0")
    total: Decimal = Decimal("0")
    max_allowed: Decimal = Decimal("0")
    pct_of_equity: Decimal = Decimal("0")


class RiskDecision(_FrozenModel):
    approved: bool
    outcome: RiskOutcome
    symbol: str
    side: Side
    config_hash: str
    input_hash: str
    final_volume: Optional[Decimal] = None
    raw_volume: Optional[Decimal] = None
    monetary_risk: Optional[Decimal] = None
    risk_pct_of_equity: Optional[Decimal] = None
    gross_rr: Optional[Decimal] = None
    effective_rr: Optional[Decimal] = None
    effective_risk_price: Optional[Decimal] = None
    effective_reward_price: Optional[Decimal] = None
    costs: RiskCosts
    exposure: ExposureSnapshot
    checks: tuple[RiskCheck, ...]
    failed_checks: tuple[RiskCheck, ...]
    reasons: tuple[str, ...]
    limits: dict[str, str] = Field(default_factory=dict)
