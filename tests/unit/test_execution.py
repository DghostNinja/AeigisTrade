"""Order idempotency, broker faults and recovery drills (P0-3, spec §8)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from aeigis.approval import (
    ApprovalStatus,
    ApprovalStore,
    TradeApprovalService,
    TradeProposalInput,
)
from aeigis.contracts.enums import Side, Venue
from aeigis.execution import (
    ExecutionNotAuthorized,
    ExecutionService,
    FakeBroker,
    OrderIntent,
    OrderState,
    OrderStore,
    UnreconciledStateError,
    make_client_order_id,
)
from aeigis.journal import JournalStore
from aeigis.modes import ModeConfig, ModeManager, OperatingMode
from aeigis.riskstate import RiskStateStore
from aeigis.notify import AlertDispatcher, AlertEventType, MemoryChannel
from aeigis.risk import evaluate
from tests.unit.risk_fixtures import NOW, make_request


def _intent(proposal_id: str = "prop-1", volume: str = "0.10") -> OrderIntent:
    return OrderIntent(
        proposal_id=proposal_id,
        symbol="EUR/USD",
        venue=Venue.OANDA,
        side=Side.LONG,
        volume=Decimal(volume),
        reference_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
    )


class TestClientOrderIds:
    def test_ids_are_deterministic_and_intent_specific(self) -> None:
        first = make_client_order_id(_intent())
        second = make_client_order_id(_intent())
        other = make_client_order_id(_intent(proposal_id="prop-2"))
        assert first == second
        assert first != other
        assert first.startswith("aeigis-")


class TestIdempotentSubmission:
    def test_double_submit_yields_one_order_and_one_broker_call(self) -> None:
        store = OrderStore(":memory:")
        broker = FakeBroker()
        service = ExecutionService(store, broker)
        first = service.submit(_intent(), occurred_at=NOW)
        second = service.submit(_intent(), occurred_at=NOW + timedelta(minutes=1))
        assert first.state is OrderState.FILLED
        assert second.client_order_id == first.client_order_id
        assert broker.submit_calls == 1
        assert store.counts()["orders"] == 1
        assert store.counts()["fills"] == 1
        assert len(store.events(first.client_order_id)) == 2

    def test_partial_fill_then_full_fill(self) -> None:
        intent = _intent()
        client_order_id = make_client_order_id(intent)
        store = OrderStore(":memory:")
        broker = FakeBroker(
            partial_fills={client_order_id: ("0.04", "0.10")}
        )
        service = ExecutionService(store, broker)
        partial = service.submit(intent, occurred_at=NOW)
        assert partial.state is OrderState.PARTIAL
        assert partial.filled_volume == Decimal("0.04")
        assert len(store.fills(client_order_id)) == 1

        broker.fill_next(client_order_id, occurred_at=NOW)
        filled = service.refresh(client_order_id, occurred_at=NOW)
        assert filled.state is OrderState.FILLED
        assert filled.filled_volume == Decimal("0.10")
        assert len(store.fills(client_order_id)) == 2

    def test_broker_rejection_is_recorded_and_notified(self) -> None:
        channel = MemoryChannel()
        store = OrderStore(":memory:")
        broker = FakeBroker(reject_next_submits=1)
        service = ExecutionService(
            store, broker, notifier=AlertDispatcher([channel])
        )
        record = service.submit(_intent(), occurred_at=NOW)
        assert record.state is OrderState.REJECTED
        assert record.filled_volume == Decimal("0")
        assert store.fills(record.client_order_id) == []
        assert AlertEventType.TRADE_REJECTED in [
            alert.event_type for alert in channel.alerts
        ]

    def test_cancel_is_idempotent(self) -> None:
        store = OrderStore(":memory:")
        broker = FakeBroker(fill_on_submit=False)
        service = ExecutionService(store, broker)
        record = service.submit(_intent(), occurred_at=NOW)
        assert record.state is OrderState.SUBMITTED
        canceled = service.cancel(record.client_order_id, occurred_at=NOW)
        assert canceled.state is OrderState.CANCELED
        again = service.cancel(
            record.client_order_id, occurred_at=NOW + timedelta(minutes=1)
        )
        assert again.state is OrderState.CANCELED
        assert broker.cancel_calls == 1


class TestNetworkRecovery:
    def test_network_failure_before_accept_recovers_without_duplicate(self) -> None:
        with JournalStore(":memory:") as journal:
            store = OrderStore(":memory:")
            broker = FakeBroker(fail_next_submits=1)
            service = ExecutionService(store, broker, journal=journal)
            intent = _intent()
            uncertain = service.submit(intent, occurred_at=NOW)
            assert uncertain.state is OrderState.SUBMITTED
            assert uncertain.last_error is not None
            assert not broker.has_order(uncertain.client_order_id)

            recovered = service.recover_in_flight(occurred_at=NOW)
            assert [record.state for record in recovered] == [OrderState.FILLED]
            assert broker.submit_calls == 2
            assert store.counts()["orders"] == 1
            assert journal.verify_audit_chain() is True

    def test_network_failure_after_accept_adopts_broker_state(self) -> None:
        store = OrderStore(":memory:")
        broker = FakeBroker(accept_then_fail_next=1)
        service = ExecutionService(store, broker)
        record = service.submit(_intent(), occurred_at=NOW)
        assert record.state is OrderState.SUBMITTED
        assert record.last_error is not None
        assert broker.has_order(record.client_order_id)

        recovered = service.recover_in_flight(occurred_at=NOW)
        assert [item.state for item in recovered] == [OrderState.FILLED]
        assert broker.submit_calls == 1
        assert store.counts()["orders"] == 1
        assert store.counts()["fills"] == 1

    def test_restart_mid_flight_recovery_preserves_audit_trail(self, tmp_path) -> None:
        order_db = str(tmp_path / "orders.db")
        journal_db = str(tmp_path / "journal.db")
        broker = FakeBroker(fail_next_submits=1)
        intent = _intent()

        with OrderStore(order_db) as store, JournalStore(journal_db) as journal:
            service = ExecutionService(store, broker, journal=journal)
            uncertain = service.submit(intent, occurred_at=NOW)
            assert uncertain.state is OrderState.SUBMITTED
            client_order_id = uncertain.client_order_id

        with OrderStore(order_db) as store, JournalStore(journal_db) as journal:
            assert journal.verify_audit_chain() is True
            service = ExecutionService(store, broker, journal=journal)
            recovered = service.recover_in_flight(
                occurred_at=NOW + timedelta(minutes=1)
            )
            assert [item.state for item in recovered] == [OrderState.FILLED]
            assert store.require(client_order_id).state is OrderState.FILLED
            assert store.counts()["orders"] == 1
            assert store.counts()["fills"] == 1
            actions = [entry.action for entry in journal.audit_entries()]
            assert "ORDER_CREATED" in actions
            assert "ORDER_SUBMIT_UNCERTAIN" in actions
            assert journal.verify_audit_chain() is True


class TestLiveExecutionGate:
    def _approved_record(self):
        decision = evaluate(make_request())
        proposal = TradeProposalInput(
            proposal_id="prop-live",
            symbol="EUR/USD",
            venue=Venue.OANDA,
            side=Side.LONG,
            entry_price=Decimal("1.1000"),
            stop_loss=Decimal("1.0950"),
            take_profit=Decimal("1.1100"),
        )
        store = ApprovalStore(":memory:")
        service = TradeApprovalService(store)
        service.register(
            proposal,
            decision,
            mode=OperatingMode.LIVE,
            occurred_at=NOW,
        )
        return service.approve(
            "prop-live",
            actor="human",
            occurred_at=NOW,
            human_authorized=True,
        )

    def test_live_submit_requires_approved_proposal(self) -> None:
        store = OrderStore(":memory:")
        broker = FakeBroker()
        service = ExecutionService(store, broker)
        live_intent = _intent(proposal_id="prop-live")
        with pytest.raises(ExecutionNotAuthorized):
            service.submit(
                live_intent, occurred_at=NOW, mode=OperatingMode.LIVE
            )
        assert broker.submit_calls == 0

    def test_live_submit_with_approval_succeeds(self) -> None:
        approved = self._approved_record()
        assert approved.status is ApprovalStatus.APPROVED
        store = OrderStore(":memory:")
        broker = FakeBroker()
        service = ExecutionService(store, broker)
        assert service.reconcile(occurred_at=NOW).reconciled is True
        record = service.submit(
            _intent(proposal_id="prop-live"),
            occurred_at=NOW,
            mode=OperatingMode.LIVE,
            approval=approved,
        )
        assert record.state is OrderState.FILLED
        assert broker.submit_calls == 1

    def test_live_submit_refuses_unreconciled_state(self) -> None:
        approved = self._approved_record()
        store = OrderStore(":memory:")
        broker = FakeBroker()
        service = ExecutionService(store, broker)
        with pytest.raises(UnreconciledStateError):
            service.submit(
                _intent(proposal_id="prop-live"),
                occurred_at=NOW,
                mode=OperatingMode.LIVE,
                approval=approved,
            )
        assert broker.submit_calls == 0

    def test_reconciliation_gate_blocks_until_matched(self) -> None:
        store = OrderStore(":memory:")
        broker = FakeBroker()
        service = ExecutionService(
            store, broker, enforce_reconciliation=True
        )
        with pytest.raises(UnreconciledStateError):
            service.submit(_intent(), occurred_at=NOW)

        result = service.reconcile(occurred_at=NOW)
        assert result.reconciled is True
        record = service.submit(
            _intent(proposal_id="prop-2"), occurred_at=NOW
        )
        assert record.state is OrderState.FILLED


def test_live_execution_integrates_mode_and_approval_services() -> None:
    decision = evaluate(make_request())
    proposal = TradeProposalInput(
        proposal_id="prop-int",
        symbol="EUR/USD",
        venue=Venue.OANDA,
        side=Side.LONG,
        entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
    )
    with RiskStateStore(":memory:") as risk_state, JournalStore(
        ":memory:"
    ) as journal:
        modes = ModeManager(
            risk_state, config=ModeConfig(live_enabled=True), journal=journal
        )
        modes.enter_live(
            actor="human-operator",
            reason="go-live",
            occurred_at=NOW,
            human_authorized=True,
        )
        approvals = TradeApprovalService(
            ApprovalStore(":memory:"), journal=journal, risk_state=risk_state
        )
        approvals.register(
            proposal,
            decision,
            mode=OperatingMode.LIVE,
            occurred_at=NOW,
        )
        approvals.approve(
            "prop-int",
            actor="human-operator",
            occurred_at=NOW,
            human_authorized=True,
        )
        store = OrderStore(":memory:")
        broker = FakeBroker()
        service = ExecutionService(
            store,
            broker,
            journal=journal,
            approval_service=approvals,
            mode_manager=modes,
            risk_state=risk_state,
        )
        assert service.reconcile(occurred_at=NOW).reconciled is True
        record = service.submit(
            _intent(proposal_id="prop-int"),
            occurred_at=NOW,
            mode=OperatingMode.LIVE,
        )
        assert record.state is OrderState.FILLED
        assert journal.verify_audit_chain() is True
