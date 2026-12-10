"""Abstract broker / execution ports (Phase 9, P0-3).

Upper layers depend only on these protocols. A real broker adapter can be added
later without changing idempotency, reconciliation or the order store.
"""
from __future__ import annotations

from datetime import datetime
from typing import Protocol, Sequence, runtime_checkable

from aeigis.execution.models import (
    BrokerSnapshot,
    Fill,
    OrderRequest,
    OrderStatusSnapshot,
)


@runtime_checkable
class ExecutionPort(Protocol):
    def submit(self, request: OrderRequest) -> OrderStatusSnapshot: ...

    def cancel(
        self, client_order_id: str, *, occurred_at: datetime
    ) -> OrderStatusSnapshot: ...

    def status(self, client_order_id: str) -> OrderStatusSnapshot: ...

    def fills(self, client_order_id: str) -> Sequence[Fill]: ...


@runtime_checkable
class BrokerPort(ExecutionPort, Protocol):
    def snapshot(self) -> BrokerSnapshot: ...
