"""Deterministic in-memory broker for P0-3 tests and offline development.

No network, no clock reads, no randomness. The fake can simulate rejections,
partial fills, delayed orders and two kinds of network faults:
``fail_next_submits`` (request never reached the broker) and
``accept_then_fail_next`` (the broker accepted the order but the response was
lost). It deduplicates by ``client_order_id`` exactly like a real execution port.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterable, Mapping, Optional, Sequence

from aeigis.contracts.account import Position
from aeigis.execution.errors import BrokerNetworkError, UnknownOrderError
from aeigis.execution.models import (
    OPEN_ORDER_STATES,
    BrokerSnapshot,
    Fill,
    OrderRequest,
    OrderState,
    OrderStatusSnapshot,
)

_DEFAULT_TIME = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc)


@dataclass
class _BrokerOrder:
    request: OrderRequest
    broker_order_id: str
    state: OrderState
    filled_volume: Decimal = Decimal("0")
    avg_fill_price: Optional[Decimal] = None
    fills: list[Fill] = field(default_factory=list)
    schedule: list[Decimal] = field(default_factory=list)
    schedule_index: int = 0
    raw_status: str = ""

    @property
    def reference_price(self) -> Decimal:
        return self.request.price or Decimal("1")

    def snapshot(self, occurred_at: datetime) -> OrderStatusSnapshot:
        return OrderStatusSnapshot(
            client_order_id=self.request.client_order_id,
            broker_order_id=self.broker_order_id,
            state=self.state,
            filled_volume=self.filled_volume,
            avg_fill_price=self.avg_fill_price,
            remaining_volume=self.request.volume - self.filled_volume,
            updated_at=occurred_at,
            raw_status=self.raw_status or self.state.value,
        )


class FakeBroker:
    def __init__(
        self,
        *,
        positions: Sequence[Position] = (),
        reject_client_ids: Iterable[str] = (),
        reject_next_submits: int = 0,
        fail_next_submits: int = 0,
        accept_then_fail_next: int = 0,
        partial_fills: Optional[Mapping[str, Sequence[object]]] = None,
        fill_on_submit: bool = True,
        delay_client_ids: Iterable[str] = (),
        source: str = "fake-broker",
        now: datetime = _DEFAULT_TIME,
    ) -> None:
        self._positions = list(positions)
        self._reject_ids = set(reject_client_ids)
        self._reject_next = int(reject_next_submits)
        self._fail_next = int(fail_next_submits)
        self._accept_then_fail = int(accept_then_fail_next)
        self._partial_fills = {
            key: [Decimal(str(value)) for value in values]
            for key, values in (partial_fills or {}).items()
        }
        self._fill_on_submit = fill_on_submit
        self._delay_ids = set(delay_client_ids)
        self._source = source
        self._now = now
        self._orders: dict[str, _BrokerOrder] = {}
        self._sequence = 0
        self.submit_calls = 0
        self.cancel_calls = 0
        self.status_calls = 0

    @property
    def source(self) -> str:
        return self._source

    def _next_broker_id(self) -> str:
        self._sequence += 1
        return f"FAKE-{self._sequence:08d}"

    def _fill_price(self, order: _BrokerOrder) -> Decimal:
        return order.reference_price

    def _append_fill(
        self, order: _BrokerOrder, cumulative: Decimal, occurred_at: datetime
    ) -> None:
        requested = order.request.volume
        target = min(cumulative, requested)
        if target <= order.filled_volume:
            return
        delta = target - order.filled_volume
        price = self._fill_price(order)
        prior_notional = (
            order.avg_fill_price * order.filled_volume
            if order.avg_fill_price is not None
            else Decimal("0")
        )
        new_filled = target
        order.avg_fill_price = (
            (prior_notional + price * delta) / new_filled
            if new_filled > 0
            else None
        )
        order.fills.append(
            Fill(
                fill_id=f"{order.request.client_order_id}:{len(order.fills) + 1}",
                client_order_id=order.request.client_order_id,
                occurred_at=occurred_at,
                price=price,
                volume=delta,
                commission=Decimal("0"),
            )
        )
        order.filled_volume = new_filled
        order.state = (
            OrderState.FILLED if new_filled >= requested else OrderState.PARTIAL
        )
        order.raw_status = order.state.value

    def _new_order(
        self,
        request: OrderRequest,
        *,
        occurred_at: datetime,
        rejected: bool = False,
    ) -> _BrokerOrder:
        order = _BrokerOrder(
            request=request,
            broker_order_id=self._next_broker_id(),
            state=OrderState.REJECTED if rejected else OrderState.SUBMITTED,
            raw_status="REJECTED" if rejected else "SUBMITTED",
        )
        self._orders[request.client_order_id] = order
        if rejected:
            return order
        schedule = self._partial_fills.get(request.client_order_id)
        if schedule:
            order.schedule = list(schedule)
            order.schedule_index = 0
            cumulative = order.schedule[order.schedule_index]
            order.schedule_index += 1
            self._append_fill(order, cumulative, occurred_at)
        elif self._fill_on_submit and request.client_order_id not in self._delay_ids:
            self._append_fill(order, request.volume, occurred_at)
        return order

    def submit(self, request: OrderRequest) -> OrderStatusSnapshot:
        self.submit_calls += 1
        self._now = request.submitted_at
        existing = self._orders.get(request.client_order_id)
        if existing is not None:
            return existing.snapshot(self._now)
        if self._reject_next > 0 or request.client_order_id in self._reject_ids:
            if self._reject_next > 0:
                self._reject_next -= 1
            order = self._new_order(
                request, occurred_at=self._now, rejected=True
            )
            return order.snapshot(self._now)
        if self._fail_next > 0:
            self._fail_next -= 1
            raise BrokerNetworkError("simulated network failure before accept")
        if self._accept_then_fail > 0:
            self._accept_then_fail -= 1
            self._new_order(request, occurred_at=self._now)
            raise BrokerNetworkError("simulated network failure after accept")
        order = self._new_order(request, occurred_at=self._now)
        return order.snapshot(self._now)

    def fill_next(
        self,
        client_order_id: str,
        *,
        occurred_at: Optional[datetime] = None,
    ) -> OrderStatusSnapshot:
        order = self._orders.get(client_order_id)
        if order is None:
            raise UnknownOrderError(client_order_id)
        moment = occurred_at or self._now
        self._now = moment
        if order.state.terminal:
            return order.snapshot(moment)
        if order.schedule_index < len(order.schedule):
            cumulative = order.schedule[order.schedule_index]
            order.schedule_index += 1
            self._append_fill(order, cumulative, moment)
        else:
            self._append_fill(order, order.request.volume, moment)
        return order.snapshot(moment)

    def cancel(
        self, client_order_id: str, *, occurred_at: datetime
    ) -> OrderStatusSnapshot:
        self.cancel_calls += 1
        self._now = occurred_at
        order = self._orders.get(client_order_id)
        if order is None:
            raise UnknownOrderError(client_order_id)
        if not order.state.terminal:
            order.state = OrderState.CANCELED
            order.raw_status = "CANCELED"
        return order.snapshot(occurred_at)

    def status(self, client_order_id: str) -> OrderStatusSnapshot:
        self.status_calls += 1
        order = self._orders.get(client_order_id)
        if order is None:
            raise UnknownOrderError(client_order_id)
        return order.snapshot(self._now)

    def fills(self, client_order_id: str) -> list[Fill]:
        order = self._orders.get(client_order_id)
        if order is None:
            raise UnknownOrderError(client_order_id)
        return list(order.fills)

    def snapshot(self) -> BrokerSnapshot:
        open_orders = tuple(
            order.snapshot(self._now)
            for order in self._orders.values()
            if order.state in OPEN_ORDER_STATES
        )
        return BrokerSnapshot(
            occurred_at=self._now,
            source=self._source,
            positions=tuple(self._positions),
            open_orders=open_orders,
        )

    def set_positions(self, positions: Sequence[Position]) -> None:
        self._positions = list(positions)

    @property
    def positions(self) -> tuple[Position, ...]:
        return tuple(self._positions)

    def has_order(self, client_order_id: str) -> bool:
        return client_order_id in self._orders
