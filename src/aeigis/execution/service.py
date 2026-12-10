"""Idempotent order submission, recovery and reconciliation (P0-3)."""
from __future__ import annotations

from datetime import datetime
from typing import Optional, Sequence

from aeigis.approval.models import (
    ApprovalRecord,
    ApprovalStatus,
    ExecutionNotAuthorized,
)
from aeigis.approval.service import TradeApprovalService
from aeigis.contracts.account import Position
from aeigis.contracts.timestamps import ensure_utc
from aeigis.execution.errors import BrokerNetworkError, UnknownOrderError
from aeigis.execution.ids import make_client_order_id
from aeigis.execution.models import (
    Fill,
    OrderIntent,
    OrderRecord,
    OrderRequest,
    OrderState,
    OrderStatusSnapshot,
    ReconciliationResult,
)
from aeigis.execution.ports import BrokerPort
from aeigis.execution.reconciliation import Reconciler
from aeigis.execution.store import OrderStore
from aeigis.journal.models import AuditRecord
from aeigis.journal.store import JournalStore
from aeigis.modes.manager import ModeManager
from aeigis.modes.models import OperatingMode
from aeigis.notify.dispatcher import AlertDispatcher
from aeigis.notify.models import AlertEventType, AlertSeverity
from aeigis.riskstate.store import RiskStateStore


class ExecutionService:
    def __init__(
        self,
        store: OrderStore,
        broker: BrokerPort,
        *,
        journal: Optional[JournalStore] = None,
        notifier: Optional[AlertDispatcher] = None,
        approval_service: Optional[TradeApprovalService] = None,
        mode_manager: Optional[ModeManager] = None,
        risk_state: Optional[RiskStateStore] = None,
        state_key: str = "default",
        enforce_reconciliation: bool = False,
        actor: str = "execution",
    ) -> None:
        self._store = store
        self._broker = broker
        self._journal = journal
        self._notifier = notifier
        self._approvals = approval_service
        self._modes = mode_manager
        self._risk_state = risk_state
        self._state_key = state_key
        self._enforce_reconciliation = enforce_reconciliation
        self._actor = actor
        self._reconciler = Reconciler(
            store, broker, journal=journal, notifier=notifier
        )

    @property
    def store(self) -> OrderStore:
        return self._store

    @property
    def broker(self) -> BrokerPort:
        return self._broker

    def _audit(
        self,
        *,
        occurred_at: datetime,
        action: str,
        client_order_id: str,
        payload: dict,
    ) -> None:
        if self._journal is None:
            return
        self._journal.append_audit(
            AuditRecord(
                ts=occurred_at,
                actor=self._actor,
                action=action,
                entity="order",
                entity_id=client_order_id,
                payload=payload,
            )
        )

    def _notify(
        self,
        event_type: AlertEventType,
        *,
        occurred_at: datetime,
        message: str,
        record: OrderRecord,
        severity: AlertSeverity = AlertSeverity.INFO,
    ) -> None:
        if self._notifier is None:
            return
        self._notifier.notify(
            event_type,
            occurred_at=occurred_at,
            message=message,
            severity=severity,
            symbol=record.symbol,
            data={
                "client_order_id": record.client_order_id,
                "state": record.state.value,
                "requested_volume": str(record.requested_volume),
                "filled_volume": str(record.filled_volume),
                "is_execution_confirmation": False,
            },
        )

    def _authorize_live(
        self,
        intent: OrderIntent,
        *,
        approval: Optional[ApprovalRecord],
        mode: OperatingMode,
    ) -> None:
        if mode is not OperatingMode.LIVE:
            return
        if self._modes is not None and not self._modes.is_live():
            raise ExecutionNotAuthorized(
                "LIVE execution requires the persisted mode to be LIVE"
            )
        resolved = approval
        if resolved is None and self._approvals is not None:
            resolved = self._approvals.get(intent.proposal_id)
        if resolved is None:
            raise ExecutionNotAuthorized(
                "LIVE execution requires a human-approved proposal"
            )
        if resolved.proposal_id != intent.proposal_id:
            raise ExecutionNotAuthorized(
                "approval does not belong to this proposal"
            )
        if resolved.status is not ApprovalStatus.APPROVED or not resolved.risk_approved:
            raise ExecutionNotAuthorized(
                f"proposal is {resolved.status.value}, not APPROVED"
            )

    def _request_from_record(
        self, record: OrderRecord, *, submitted_at: datetime
    ) -> OrderRequest:
        return OrderRequest(
            client_order_id=record.client_order_id,
            proposal_id=record.proposal_id,
            symbol=record.symbol,
            venue=record.venue,
            side=record.side,
            order_type=record.order_type,
            volume=record.requested_volume,
            price=record.price,
            stop_loss=record.stop_loss,
            take_profit=record.take_profit,
            submitted_at=submitted_at,
        )

    def _apply(
        self,
        snapshot: OrderStatusSnapshot,
        *,
        occurred_at: datetime,
        fills: Sequence[Fill],
        action: str,
        detail: str = "",
    ) -> OrderRecord:
        before = self._store.require(snapshot.client_order_id)
        record = self._store.apply_snapshot(
            snapshot, fills=fills, occurred_at=occurred_at
        )
        self._store.record_event(
            occurred_at=occurred_at,
            client_order_id=record.client_order_id,
            action=action,
            previous_state=before.state,
            new_state=record.state,
            actor=self._actor,
            detail=detail,
            payload={
                "filled_volume": str(record.filled_volume),
                "broker_status": record.broker_status_raw,
            },
        )
        self._audit(
            occurred_at=occurred_at,
            action=f"ORDER_{action}",
            client_order_id=record.client_order_id,
            payload={
                "previous_state": before.state.value,
                "new_state": record.state.value,
                "filled_volume": str(record.filled_volume),
                "broker_status": record.broker_status_raw,
            },
        )
        if record.state is OrderState.FILLED:
            self._notify(
                AlertEventType.ORDER_EXECUTED,
                occurred_at=occurred_at,
                message=f"order filled for {record.symbol}",
                record=record,
            )
        elif record.state is OrderState.PARTIAL:
            self._notify(
                AlertEventType.ORDER_EXECUTED,
                occurred_at=occurred_at,
                message=f"order partially filled for {record.symbol}",
                record=record,
            )
        elif record.state is OrderState.REJECTED:
            self._notify(
                AlertEventType.TRADE_REJECTED,
                occurred_at=occurred_at,
                message=f"order rejected by broker for {record.symbol}",
                record=record,
                severity=AlertSeverity.WARNING,
            )
        return record

    def submit(
        self,
        intent: OrderIntent,
        *,
        occurred_at: datetime,
        mode: OperatingMode = OperatingMode.PAPER,
        approval: Optional[ApprovalRecord] = None,
        require_reconciled: Optional[bool] = None,
    ) -> OrderRecord:
        moment = ensure_utc(occurred_at)
        self._authorize_live(intent, approval=approval, mode=mode)
        client_order_id = make_client_order_id(intent)
        existing = self._store.get(client_order_id)
        if existing is not None:
            return existing
        should_enforce = (
            self._enforce_reconciliation or mode is OperatingMode.LIVE
            if require_reconciled is None
            else require_reconciled
        )
        if should_enforce:
            self._reconciler.assert_reconciled()

        record = OrderRecord(
            client_order_id=client_order_id,
            proposal_id=intent.proposal_id,
            symbol=intent.symbol,
            venue=intent.venue,
            side=intent.side,
            order_type=intent.order_type,
            requested_volume=intent.volume,
            filled_volume=intent.volume * 0,
            price=(
                intent.price
                if intent.price is not None
                else intent.reference_price
            ),
            stop_loss=intent.stop_loss,
            take_profit=intent.take_profit,
            state=OrderState.NEW,
            submitted_at=moment,
            updated_at=moment,
            risk_input_hash=intent.risk_input_hash,
            risk_config_hash=intent.risk_config_hash,
            strategy_version=intent.strategy_version,
            config_hash=intent.config_hash,
        )
        if not self._store.insert(record):
            return self._store.require(client_order_id)
        self._store.record_event(
            occurred_at=moment,
            client_order_id=client_order_id,
            action="CREATED",
            previous_state=None,
            new_state=OrderState.NEW,
            actor=self._actor,
            payload={"proposal_id": intent.proposal_id, "mode": mode.value},
        )
        self._audit(
            occurred_at=moment,
            action="ORDER_CREATED",
            client_order_id=client_order_id,
            payload={
                "proposal_id": intent.proposal_id,
                "mode": mode.value,
                "requested_volume": str(intent.volume),
            },
        )

        request = self._request_from_record(record, submitted_at=moment)
        try:
            snapshot = self._broker.submit(request)
        except BrokerNetworkError as exc:
            updated = self._store.mark_state(
                client_order_id,
                new_state=OrderState.SUBMITTED,
                occurred_at=moment,
                expected_states=(OrderState.NEW,),
                last_error=f"BrokerNetworkError: {exc}",
                broker_status_raw="NETWORK_ERROR",
            )
            self._store.record_event(
                occurred_at=moment,
                client_order_id=client_order_id,
                action="SUBMIT_NETWORK_ERROR",
                previous_state=OrderState.NEW,
                new_state=OrderState.SUBMITTED,
                actor=self._actor,
                detail=str(exc),
            )
            self._audit(
                occurred_at=moment,
                action="ORDER_SUBMIT_UNCERTAIN",
                client_order_id=client_order_id,
                payload={"error": type(exc).__name__, "detail": str(exc)},
            )
            return updated

        fills = self._broker.fills(client_order_id)
        return self._apply(
            snapshot,
            occurred_at=moment,
            fills=fills,
            action="SUBMITTED",
            detail="initial submit response",
        )

    def refresh(
        self, client_order_id: str, *, occurred_at: datetime
    ) -> OrderRecord:
        moment = ensure_utc(occurred_at)
        record = self._store.require(client_order_id)
        if record.state.terminal:
            return record
        snapshot = self._broker.status(client_order_id)
        fills = self._broker.fills(client_order_id)
        return self._apply(
            snapshot,
            occurred_at=moment,
            fills=fills,
            action="REFRESHED",
            detail="polled broker status",
        )

    def cancel(
        self, client_order_id: str, *, occurred_at: datetime
    ) -> OrderRecord:
        moment = ensure_utc(occurred_at)
        record = self._store.require(client_order_id)
        if record.state.terminal:
            return record
        snapshot = self._broker.cancel(client_order_id, occurred_at=moment)
        fills = self._broker.fills(client_order_id)
        return self._apply(
            snapshot,
            occurred_at=moment,
            fills=fills,
            action="CANCELED",
            detail="cancellation requested",
        )

    def recover_in_flight(
        self, *, occurred_at: datetime
    ) -> list[OrderRecord]:
        """Resolve orders left open by a crash or ambiguous network failure."""
        moment = ensure_utc(occurred_at)
        recovered: list[OrderRecord] = []
        for record in self._store.open_orders():
            previous = record.state
            try:
                snapshot = self._broker.status(record.client_order_id)
                fills = self._broker.fills(record.client_order_id)
                recovered.append(
                    self._apply(
                        snapshot,
                        occurred_at=moment,
                        fills=fills,
                        action="RECOVERED_ADOPTED",
                        detail="broker already knew the order; adopted broker state",
                    )
                )
                continue
            except UnknownOrderError:
                if record.state is OrderState.PARTIAL:
                    self._store.record_event(
                        occurred_at=moment,
                        client_order_id=record.client_order_id,
                        action="RECOVERY_UNKNOWN_PARTIAL",
                        previous_state=previous,
                        new_state=record.state,
                        actor=self._actor,
                        detail="broker does not know a partially filled order",
                    )
                    continue
            except BrokerNetworkError as exc:
                updated = self._store.mark_state(
                    record.client_order_id,
                    new_state=OrderState.SUBMITTED,
                    occurred_at=moment,
                    expected_states=(record.state,),
                    last_error=f"BrokerNetworkError: {exc}",
                    broker_status_raw="NETWORK_ERROR",
                )
                self._store.record_event(
                    occurred_at=moment,
                    client_order_id=record.client_order_id,
                    action="RECOVERY_NETWORK_ERROR",
                    previous_state=previous,
                    new_state=updated.state,
                    actor=self._actor,
                    detail=str(exc),
                )
                recovered.append(updated)
                continue

            request = self._request_from_record(record, submitted_at=moment)
            try:
                snapshot = self._broker.submit(request)
            except BrokerNetworkError as exc:
                updated = self._store.mark_state(
                    record.client_order_id,
                    new_state=OrderState.SUBMITTED,
                    occurred_at=moment,
                    expected_states=(record.state,),
                    last_error=f"BrokerNetworkError: {exc}",
                    broker_status_raw="NETWORK_ERROR",
                )
                self._store.record_event(
                    occurred_at=moment,
                    client_order_id=record.client_order_id,
                    action="RECOVERY_RESUBMIT_FAILED",
                    previous_state=previous,
                    new_state=updated.state,
                    actor=self._actor,
                    detail=str(exc),
                )
                recovered.append(updated)
                continue
            fills = self._broker.fills(record.client_order_id)
            recovered.append(
                self._apply(
                    snapshot,
                    occurred_at=moment,
                    fills=fills,
                    action="RECOVERED_RESUBMITTED",
                    detail="broker did not know the order; resubmitted same client id",
                )
            )
        return recovered

    def reconcile(
        self,
        *,
        occurred_at: datetime,
        local_positions: Optional[Sequence[Position]] = None,
    ) -> ReconciliationResult:
        positions = local_positions
        if positions is None and self._risk_state is not None:
            positions = self._risk_state.get_open_positions(self._state_key)
        return self._reconciler.run(
            occurred_at=occurred_at, local_positions=positions
        )

    def last_reconciliation(self) -> Optional[ReconciliationResult]:
        return self._reconciler.last_result()

    def assert_reconciled(self) -> ReconciliationResult:
        return self._reconciler.assert_reconciled()
