"""Order, fill, broker-snapshot and reconciliation contracts (P0-3)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.account import Position
from aeigis.contracts.enums import OrderType, Side, Venue
from aeigis.contracts.timestamps import ensure_utc, parse_iso_utc


class OrderState(str, Enum):
    NEW = "NEW"
    SUBMITTED = "SUBMITTED"
    PARTIAL = "PARTIAL"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELED = "CANCELED"

    @property
    def terminal(self) -> bool:
        return self in (OrderState.FILLED, OrderState.REJECTED, OrderState.CANCELED)


OPEN_ORDER_STATES = frozenset(
    {OrderState.NEW, OrderState.SUBMITTED, OrderState.PARTIAL}
)


class ReconciliationStatus(str, Enum):
    MATCH = "MATCH"
    DRIFT = "DRIFT"


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def _decimal(value: object) -> Decimal:
    return Decimal(str(value))


def _to_utc(value: object) -> datetime:
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)  # type: ignore[arg-type]


class OrderIntent(_FrozenModel):
    proposal_id: str
    symbol: str
    venue: Venue
    side: Side
    order_type: OrderType = OrderType.MARKET
    volume: Decimal
    price: Optional[Decimal] = None
    reference_price: Optional[Decimal] = None
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    risk_input_hash: Optional[str] = None
    risk_config_hash: Optional[str] = None
    strategy_version: str = ""
    config_hash: str = ""

    @field_validator(
        "volume", "price", "reference_price", "stop_loss", "take_profit",
        mode="before",
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("volume")
    @classmethod
    def _volume_positive(cls, value: Decimal) -> Decimal:
        if value <= Decimal("0"):
            raise ValueError("volume must be > 0")
        return value

    @field_validator("price", "reference_price", "stop_loss", "take_profit")
    @classmethod
    def _price_positive(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is not None and value <= Decimal("0"):
            raise ValueError("prices must be > 0")
        return value

    @field_validator("proposal_id", "symbol")
    @classmethod
    def _not_empty(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("proposal_id and symbol must not be empty")
        return text


class OrderRequest(_FrozenModel):
    """Broker-facing order request. ``client_order_id`` is the idempotency key."""

    client_order_id: str
    proposal_id: str
    symbol: str
    venue: Venue
    side: Side
    order_type: OrderType
    volume: Decimal
    price: Optional[Decimal] = None
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    submitted_at: datetime

    @field_validator("volume", "price", "stop_loss", "take_profit", mode="before")
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("submitted_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)


class Fill(_FrozenModel):
    fill_id: str
    client_order_id: str
    occurred_at: datetime
    price: Decimal
    volume: Decimal
    commission: Decimal = Decimal("0")

    @field_validator("price", "volume", "commission", mode="before")
    @classmethod
    def _coerce_decimal(cls, value: object) -> Decimal:
        return _decimal(value)

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)


class OrderStatusSnapshot(_FrozenModel):
    client_order_id: str
    broker_order_id: Optional[str] = None
    state: OrderState
    filled_volume: Decimal = Decimal("0")
    avg_fill_price: Optional[Decimal] = None
    remaining_volume: Decimal = Decimal("0")
    updated_at: datetime
    raw_status: str = ""

    @field_validator(
        "filled_volume", "avg_fill_price", "remaining_volume", mode="before"
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("updated_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)


class OrderRecord(_FrozenModel):
    client_order_id: str
    proposal_id: str
    venue_order_id: Optional[str] = None
    symbol: str
    venue: Venue
    side: Side
    order_type: OrderType
    requested_volume: Decimal
    filled_volume: Decimal = Decimal("0")
    avg_fill_price: Optional[Decimal] = None
    price: Optional[Decimal] = None
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    state: OrderState
    submitted_at: datetime
    updated_at: datetime
    broker_status_raw: str = ""
    last_error: Optional[str] = None
    risk_input_hash: Optional[str] = None
    risk_config_hash: Optional[str] = None
    strategy_version: str = ""
    config_hash: str = ""

    @field_validator(
        "requested_volume",
        "filled_volume",
        "avg_fill_price",
        "price",
        "stop_loss",
        "take_profit",
        mode="before",
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("submitted_at", "updated_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)

    @property
    def open(self) -> bool:
        return self.state in OPEN_ORDER_STATES

    @property
    def remaining_volume(self) -> Decimal:
        return self.requested_volume - self.filled_volume


class BrokerSnapshot(_FrozenModel):
    occurred_at: datetime
    source: str = "broker"
    positions: tuple[Position, ...] = ()
    open_orders: tuple[OrderStatusSnapshot, ...] = ()

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)


class ReconciliationDrift(_FrozenModel):
    kind: str
    key: str
    detail: str
    local: Optional[str] = None
    broker: Optional[str] = None


class ReconciliationResult(_FrozenModel):
    occurred_at: datetime
    source: str
    status: ReconciliationStatus
    local_orders: tuple[dict[str, Any], ...] = ()
    broker_orders: tuple[dict[str, Any], ...] = ()
    local_positions: tuple[dict[str, Any], ...] = ()
    broker_positions: tuple[dict[str, Any], ...] = ()
    drifts: tuple[ReconciliationDrift, ...] = ()
    notes: str = ""

    @field_validator("occurred_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)

    @property
    def reconciled(self) -> bool:
        return self.status is ReconciliationStatus.MATCH
