"""Local-vs-broker order and position reconciliation (Phase 9, P0-3)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.contracts.account import Position
from aeigis.contracts.timestamps import ensure_utc
from aeigis.execution.errors import UnreconciledStateError
from aeigis.execution.models import (
    OPEN_ORDER_STATES,
    ReconciliationDrift,
    ReconciliationResult,
    ReconciliationStatus,
)
from aeigis.execution.ports import BrokerPort
from aeigis.execution.store import OrderStore, _dt
from aeigis.journal.models import AuditRecord
from aeigis.journal.store import JournalStore
from aeigis.notify.dispatcher import AlertDispatcher
from aeigis.notify.models import AlertEventType, AlertSeverity


def _position_key(position: Position) -> str:
    return f"{position.symbol}|{position.side.value}"


def _aggregate_positions(
    positions: Sequence[Position],
) -> dict[str, dict[str, object]]:
    totals: dict[str, dict[str, object]] = {}
    for position in positions:
        key = _position_key(position)
        entry = totals.setdefault(
            key,
            {
                "symbol": position.symbol,
                "side": position.side.value,
                "volume": Decimal("0"),
            },
        )
        entry["volume"] = entry["volume"] + position.volume  # type: ignore[operator]
    return totals


class Reconciler:
    def __init__(
        self,
        store: OrderStore,
        broker: BrokerPort,
        *,
        journal: Optional[JournalStore] = None,
        notifier: Optional[AlertDispatcher] = None,
    ) -> None:
        self._store = store
        self._broker = broker
        self._journal = journal
        self._notifier = notifier

    def run(
        self,
        *,
        occurred_at: datetime,
        local_positions: Optional[Sequence[Position]] = None,
    ) -> ReconciliationResult:
        moment = ensure_utc(occurred_at)
        broker_snapshot = self._broker.snapshot()
        local_orders = self._store.open_orders()
        broker_open = tuple(
            order
            for order in broker_snapshot.open_orders
            if order.state in OPEN_ORDER_STATES
        )
        local_positions = tuple(local_positions or ())
        drifts: list[ReconciliationDrift] = []

        local_by_id = {order.client_order_id: order for order in local_orders}
        broker_by_id = {order.client_order_id: order for order in broker_open}
        for client_order_id in sorted(set(local_by_id) | set(broker_by_id)):
            local = local_by_id.get(client_order_id)
            broker = broker_by_id.get(client_order_id)
            if local is not None and broker is None:
                drifts.append(
                    ReconciliationDrift(
                        kind="ORDER_MISSING_ON_BROKER",
                        key=client_order_id,
                        detail="local order is open but the broker does not report it",
                        local=local.state.value,
                        broker=None,
                    )
                )
                continue
            if local is None and broker is not None:
                drifts.append(
                    ReconciliationDrift(
                        kind="ORDER_MISSING_LOCALLY",
                        key=client_order_id,
                        detail="broker order is open but the local ledger does not know it",
                        local=None,
                        broker=broker.state.value,
                    )
                )
                continue
            assert local is not None and broker is not None
            if local.state is not broker.state:
                drifts.append(
                    ReconciliationDrift(
                        kind="ORDER_STATE",
                        key=client_order_id,
                        detail="local and broker order states differ",
                        local=local.state.value,
                        broker=broker.state.value,
                    )
                )
            if local.filled_volume != broker.filled_volume:
                drifts.append(
                    ReconciliationDrift(
                        kind="ORDER_FILLED_VOLUME",
                        key=client_order_id,
                        detail="local and broker filled volumes differ",
                        local=str(local.filled_volume),
                        broker=str(broker.filled_volume),
                    )
                )

        local_position_totals = _aggregate_positions(local_positions)
        broker_position_totals = _aggregate_positions(broker_snapshot.positions)
        for key in sorted(set(local_position_totals) | set(broker_position_totals)):
            local = local_position_totals.get(key)
            broker = broker_position_totals.get(key)
            if local is None and broker is not None:
                drifts.append(
                    ReconciliationDrift(
                        kind="POSITION_MISSING_LOCALLY",
                        key=key,
                        detail="broker position has no local record",
                        local=None,
                        broker=str(broker["volume"]),
                    )
                )
            elif broker is None and local is not None:
                drifts.append(
                    ReconciliationDrift(
                        kind="POSITION_MISSING_ON_BROKER",
                        key=key,
                        detail="local position is absent at the broker",
                        local=str(local["volume"]),
                        broker=None,
                    )
                )
            elif local is not None and broker is not None:
                if local["volume"] != broker["volume"]:
                    drifts.append(
                        ReconciliationDrift(
                            kind="POSITION_VOLUME",
                            key=key,
                            detail="local and broker position volumes differ",
                            local=str(local["volume"]),
                            broker=str(broker["volume"]),
                        )
                    )

        status = (
            ReconciliationStatus.MATCH
            if not drifts
            else ReconciliationStatus.DRIFT
        )
        result = ReconciliationResult(
            occurred_at=moment,
            source=broker_snapshot.source,
            status=status,
            local_orders=tuple(
                order.model_dump(mode="json") for order in local_orders
            ),
            broker_orders=tuple(
                order.model_dump(mode="json") for order in broker_open
            ),
            local_positions=tuple(
                position.model_dump(mode="json") for position in local_positions
            ),
            broker_positions=tuple(
                position.model_dump(mode="json")
                for position in broker_snapshot.positions
            ),
            drifts=tuple(drifts),
            notes=(
                f"{len(local_orders)} local open orders, "
                f"{len(broker_open)} broker open orders, "
                f"{len(drifts)} drift(s)"
            ),
        )
        self._store.record_reconciliation(result)
        if self._journal is not None:
            self._journal.append_audit(
                AuditRecord(
                    ts=moment,
                    actor="reconciliation",
                    action=(
                        "RECONCILIATION_MATCH"
                        if result.reconciled
                        else "RECONCILIATION_DRIFT"
                    ),
                    entity="reconciliation",
                    entity_id=_dt(moment),
                    payload={
                        "source": result.source,
                        "status": result.status.value,
                        "drifts": [drift.model_dump(mode="json") for drift in drifts],
                    },
                )
            )
        if not result.reconciled and self._notifier is not None:
            self._notifier.notify(
                AlertEventType.UNEXPECTED_POSITION,
                occurred_at=moment,
                message=f"reconciliation drift detected ({len(drifts)} item(s))",
                severity=AlertSeverity.CRITICAL,
                data={
                    "source": result.source,
                    "drifts": [drift.model_dump(mode="json") for drift in drifts],
                },
            )
        return result

    def last_result(self) -> Optional[ReconciliationResult]:
        return self._store.last_reconciliation()

    def assert_reconciled(self) -> ReconciliationResult:
        result = self._store.last_reconciliation()
        if result is None:
            raise UnreconciledStateError(
                "no reconciliation has been recorded; refusing to act"
            )
        if not result.reconciled:
            raise UnreconciledStateError(
                f"last reconciliation has drift ({len(result.drifts)} item(s)); "
                "refusing to act"
            )
        return result
