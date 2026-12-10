"""Account / position / order contracts (ARCHITECTURE §4.1)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.enums import OrderStatus, OrderType, Side, Venue
from aeigis.contracts.timestamps import ensure_utc


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


class Position(_Strict):
    position_id: str
    symbol: str
    venue: Venue
    side: Side
    volume: Decimal
    entry_price: Decimal
    current_sl: Optional[Decimal] = None
    current_tp: Optional[Decimal] = None
    open_time: datetime
    swap_accrued: Optional[Decimal] = None
    unrealized_pnl: Optional[Decimal] = None
    magic: Optional[str] = None
    comment: Optional[str] = None

    @field_validator("open_time")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @field_validator("volume", "entry_price")
    @classmethod
    def _positive(cls, value: Decimal) -> Decimal:
        dec = Decimal(str(value))
        if dec <= 0:
            raise ValueError(f"must be > 0, got {dec}")
        return dec


class Order(_Strict):
    order_id: str
    client_order_id: Optional[str] = None  # idempotency key
    symbol: str
    venue: Venue
    side: Side
    type: OrderType
    requested_volume: Decimal
    filled_volume: Decimal = Decimal("0")
    status: OrderStatus
    submitted_at: datetime
    updated_at: datetime
    broker_status_raw: str = ""

    @field_validator("submitted_at", "updated_at")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @field_validator("requested_volume")
    @classmethod
    def _positive(cls, value: Decimal) -> Decimal:
        dec = Decimal(str(value))
        if dec <= 0:
            raise ValueError(f"must be > 0, got {dec}")
        return dec


class AccountSnapshot(_Strict):
    account_id: str
    currency: str
    equity: Decimal
    balance: Decimal
    margin_used: Decimal
    free_margin: Decimal
    leverage: Decimal
    open_positions: list[Position] = Field(default_factory=list)
    open_orders: list[Order] = Field(default_factory=list)
    timestamp: datetime

    @field_validator("timestamp")
    @classmethod
    def _utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)
