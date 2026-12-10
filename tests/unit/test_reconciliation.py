"""Local-vs-broker reconciliation and drift reporting (P0-3, spec §8)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

import pytest

from aeigis.contracts.enums import Side, Venue
from aeigis.execution import (
    ExecutionService,
    FakeBroker,
    OrderIntent,
    OrderState,
    OrderStore,
    Reconciler,
    ReconciliationStatus,
    UnreconciledStateError,
)
from aeigis.journal import JournalStore
from tests.unit.risk_fixtures import NOW, make_position


def _intent(proposal_id: str = "prop-1", *, delayed: bool = False) -> OrderIntent:
    return OrderIntent(
        proposal_id=proposal_id,
        symbol="EUR/USD",
        venue=Venue.OANDA,
        side=Side.LONG,
        volume=Decimal("0.10"),
        reference_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
    )


def test_reconciliation_matches_after_restart(tmp_path) -> None:
    order_db = str(tmp_path / "orders.db")
    journal_db = str(tmp_path / "journal.db")
    position = make_position(volume="0.10", entry_price="1.1000")
    broker = FakeBroker(positions=[position])

    with OrderStore(order_db) as store, JournalStore(journal_db) as journal:
        service = ExecutionService(store, broker, journal=journal)
        record = service.submit(_intent(), occurred_at=NOW)
        assert record.state is OrderState.FILLED

    with OrderStore(order_db) as store, JournalStore(journal_db) as journal:
        assert journal.verify_audit_chain() is True
        service = ExecutionService(store, broker, journal=journal)
        result = service.reconcile(
            occurred_at=NOW + timedelta(minutes=1),
            local_positions=[position],
        )
        assert result.status is ReconciliationStatus.MATCH
        assert result.reconciled is True
        assert service.assert_reconciled().reconciled is True
        assert store.counts()["reconciliations"] == 1
        assert journal.verify_audit_chain() is True


def test_reconciliation_reports_missing_broker_order(tmp_path) -> None:
    order_db = str(tmp_path / "orders.db")
    journal_db = str(tmp_path / "journal.db")
    broker = FakeBroker(fill_on_submit=False)
    with OrderStore(order_db) as store, JournalStore(journal_db) as journal:
        service = ExecutionService(store, broker, journal=journal)
        record = service.submit(_intent(), occurred_at=NOW)
        assert record.state is OrderState.SUBMITTED

    with OrderStore(order_db) as store, JournalStore(journal_db) as journal:
        empty_broker = FakeBroker()
        service = ExecutionService(store, empty_broker, journal=journal)
        result = service.reconcile(
            occurred_at=NOW + timedelta(minutes=1)
        )
        assert result.status is ReconciliationStatus.DRIFT
        assert any(
            drift.kind == "ORDER_MISSING_ON_BROKER" for drift in result.drifts
        )
        with pytest.raises(UnreconciledStateError):
            service.assert_reconciled()
        assert store.counts()["reconciliations"] == 1
        assert journal.verify_audit_chain() is True
        actions = [entry.action for entry in journal.audit_entries()]
        assert "RECONCILIATION_DRIFT" in actions


def test_reconciliation_reports_position_drift() -> None:
    store = OrderStore(":memory:")
    position = make_position(volume="0.10", entry_price="1.1000")
    broker = FakeBroker(positions=[position])
    reconciler = Reconciler(store, broker)

    drift = reconciler.run(occurred_at=NOW, local_positions=())
    assert drift.status is ReconciliationStatus.DRIFT
    assert any(
        item.kind == "POSITION_MISSING_LOCALLY" for item in drift.drifts
    )

    matched = reconciler.run(
        occurred_at=NOW + timedelta(minutes=1),
        local_positions=[position],
    )
    assert matched.status is ReconciliationStatus.MATCH
    assert reconciler.assert_reconciled().reconciled is True


def test_restart_mid_flight_then_reconciles(tmp_path) -> None:
    order_db = str(tmp_path / "orders.db")
    journal_db = str(tmp_path / "journal.db")
    broker = FakeBroker(fail_next_submits=1)
    intent = _intent()
    with OrderStore(order_db) as store, JournalStore(journal_db) as journal:
        service = ExecutionService(store, broker, journal=journal)
        record = service.submit(intent, occurred_at=NOW)
        assert record.state is OrderState.SUBMITTED
        client_order_id = record.client_order_id

    with OrderStore(order_db) as store, JournalStore(journal_db) as journal:
        service = ExecutionService(store, broker, journal=journal)
        recovered = service.recover_in_flight(
            occurred_at=NOW + timedelta(minutes=1)
        )
        assert [item.state for item in recovered] == [OrderState.FILLED]
        result = service.reconcile(
            occurred_at=NOW + timedelta(minutes=2)
        )
        assert result.status is ReconciliationStatus.MATCH
        assert store.require(client_order_id).state is OrderState.FILLED
        assert journal.verify_audit_chain() is True
