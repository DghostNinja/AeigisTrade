"""Human per-trade approval workflow (P0-2, spec §8)."""
from __future__ import annotations

import sqlite3
from datetime import timedelta
from decimal import Decimal

import pytest

from aeigis.approval import (
    ApprovalStatus,
    ApprovalStore,
    ApprovalTamperedError,
    ExecutionNotAuthorized,
    HumanApprovalRequired,
    ProposalConflict,
    RiskRejectedCannotBeApproved,
    TradeApprovalService,
    TradeProposalInput,
)
from aeigis.contracts.enums import Side, Venue
from aeigis.journal import JournalStore
from aeigis.modes import OperatingMode
from aeigis.notify import AlertDispatcher, AlertEventType, MemoryChannel
from aeigis.risk import evaluate
from aeigis.riskstate import RiskStateStore
from tests.unit.risk_fixtures import NOW, make_request


def _proposal(proposal_id: str = "prop-1") -> TradeProposalInput:
    return TradeProposalInput(
        proposal_id=proposal_id,
        symbol="EUR/USD",
        venue=Venue.OANDA,
        side=Side.LONG,
        entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
        rationale=("BOS -> OB retest -> M5 confirmation",),
        data_reference="candles:OANDA:EUR/USD@2026-06-01T12:00Z",
        strategy_version="smc-1.0.0",
        config_hash="cfg-hash",
    )


def _approved_decision():
    decision = evaluate(make_request())
    assert decision.approved is True
    return decision


def _rejected_decision():
    decision = evaluate(make_request(stop_loss=None))
    assert decision.approved is False
    return decision


def _service(
    *,
    journal=None,
    notifier=None,
    risk_state=None,
    store=None,
) -> TradeApprovalService:
    return TradeApprovalService(
        store or ApprovalStore(":memory:"),
        journal=journal,
        notifier=notifier,
        risk_state=risk_state,
    )


class TestApprovalWorkflow:
    def test_risk_approved_becomes_pending_and_notifies(self) -> None:
        channel = MemoryChannel()
        with JournalStore(":memory:") as journal, RiskStateStore(
            ":memory:"
        ) as risk_state:
            service = _service(
                journal=journal,
                notifier=AlertDispatcher([channel]),
                risk_state=risk_state,
            )
            record = service.register(
                _proposal(),
                _approved_decision(),
                mode=OperatingMode.LIVE,
                occurred_at=NOW,
                session_id="session-1",
            )
            assert record.status is ApprovalStatus.PENDING_APPROVAL
            assert record.risk_approved is True
            assert record.executable is False
            assert [a.event_type for a in channel.alerts] == [
                AlertEventType.APPROVAL_REQUIRED
            ]
            assert all(a.is_execution_confirmation is False for a in channel.alerts)
            actions = [entry.action for entry in journal.audit_entries()]
            assert actions == ["PROPOSAL_PENDING_APPROVAL"]
            assert journal.verify_audit_chain() is True
            counters = risk_state.get_session_counters("default", "session-1")
            assert counters is not None
            assert counters.proposals == 1
            assert counters.approved == 0

    def test_no_automated_approval_path(self) -> None:
        channel = MemoryChannel()
        with JournalStore(":memory:") as journal:
            service = _service(
                journal=journal, notifier=AlertDispatcher([channel])
            )
            service.register(
                _proposal(),
                _approved_decision(),
                mode=OperatingMode.LIVE,
                occurred_at=NOW,
            )
            with pytest.raises(HumanApprovalRequired):
                service.approve(
                    "prop-1", actor="human", occurred_at=NOW
                )
            with pytest.raises(HumanApprovalRequired):
                service.approve(
                    "prop-1",
                    actor="ai-agent",
                    occurred_at=NOW,
                    human_authorized=True,
                )
            assert service.require("prop-1").status is (
                ApprovalStatus.PENDING_APPROVAL
            )
            assert [a.event_type for a in channel.alerts] == [
                AlertEventType.APPROVAL_REQUIRED
            ]
            assert "TRADE_APPROVED" not in [
                entry.action for entry in journal.audit_entries()
            ]

    def test_human_approval_is_recorded_and_audited(self) -> None:
        channel = MemoryChannel()
        with JournalStore(":memory:") as journal, RiskStateStore(
            ":memory:"
        ) as risk_state:
            store = ApprovalStore(":memory:")
            service = TradeApprovalService(
                store,
                journal=journal,
                notifier=AlertDispatcher([channel]),
                risk_state=risk_state,
            )
            service.register(
                _proposal(),
                _approved_decision(),
                mode=OperatingMode.LIVE,
                occurred_at=NOW,
                session_id="s1",
            )
            decided_at = NOW + timedelta(minutes=2)
            record = service.approve(
                "prop-1",
                actor="human-operator",
                occurred_at=decided_at,
                reason="reviewed chart",
                human_authorized=True,
                session_id="s1",
            )
            assert record.status is ApprovalStatus.APPROVED
            assert record.executable is True
            assert record.decided_by == "human-operator"
            assert record.decided_at == decided_at
            assert record.decision_reason == "reviewed chart"

            events = store.events("prop-1")
            assert [event.action.value for event in events] == [
                "PROPOSED",
                "APPROVED",
            ]
            approved_event = events[-1]
            assert approved_event.actor == "human-operator"
            assert approved_event.human_authorized is True
            assert approved_event.occurred_at == decided_at

            actions = [entry.action for entry in journal.audit_entries()]
            assert "TRADE_APPROVED" in actions
            assert journal.verify_audit_chain() is True
            assert AlertEventType.TRADE_APPROVED in [
                alert.event_type for alert in channel.alerts
            ]
            counters = risk_state.get_session_counters("default", "s1")
            assert counters is not None
            assert counters.approved == 1

    def test_approval_is_idempotent(self) -> None:
        with JournalStore(":memory:") as journal:
            store = ApprovalStore(":memory:")
            service = TradeApprovalService(store, journal=journal)
            service.register(
                _proposal(),
                _approved_decision(),
                mode=OperatingMode.LIVE,
                occurred_at=NOW,
            )
            first = service.approve(
                "prop-1",
                actor="human",
                occurred_at=NOW,
                human_authorized=True,
            )
            audit_after_first = len(journal.audit_entries())
            second = service.approve(
                "prop-1",
                actor="human",
                occurred_at=NOW + timedelta(minutes=5),
                human_authorized=True,
            )
            assert second == first
            assert [e.action.value for e in store.events("prop-1")] == [
                "PROPOSED",
                "APPROVED",
            ]
            assert len(journal.audit_entries()) == audit_after_first

    def test_rejection_is_recorded_and_idempotent(self) -> None:
        channel = MemoryChannel()
        with JournalStore(":memory:") as journal:
            store = ApprovalStore(":memory:")
            service = TradeApprovalService(
                store, journal=journal, notifier=AlertDispatcher([channel])
            )
            service.register(
                _proposal(),
                _approved_decision(),
                mode=OperatingMode.LIVE,
                occurred_at=NOW,
            )
            rejected = service.reject(
                "prop-1",
                actor="human",
                occurred_at=NOW,
                reason="spread too wide",
                human_authorized=True,
            )
            assert rejected.status is ApprovalStatus.REJECTED
            assert rejected.decision_reason == "spread too wide"
            assert rejected.executable is False
            again = service.reject(
                "prop-1",
                actor="human",
                occurred_at=NOW,
                reason="duplicate",
                human_authorized=True,
            )
            assert again.status is ApprovalStatus.REJECTED
            assert [e.action.value for e in store.events("prop-1")] == [
                "PROPOSED",
                "REJECTED",
            ]
            assert "TRADE_REJECTED_BY_HUMAN" in [
                entry.action for entry in journal.audit_entries()
            ]
            with pytest.raises(Exception):
                service.approve(
                    "prop-1",
                    actor="human",
                    occurred_at=NOW,
                    human_authorized=True,
                )

    def test_risk_rejected_can_never_be_approved(self) -> None:
        with JournalStore(":memory:") as journal:
            service = _service(journal=journal)
            record = service.register(
                _proposal(),
                _rejected_decision(),
                mode=OperatingMode.LIVE,
                occurred_at=NOW,
            )
            assert record.status is ApprovalStatus.RISK_REJECTED
            assert record.risk_approved is False
            with pytest.raises(RiskRejectedCannotBeApproved):
                service.approve(
                    "prop-1",
                    actor="human",
                    occurred_at=NOW,
                    human_authorized=True,
                )
            with pytest.raises(RiskRejectedCannotBeApproved):
                service.assert_executable("prop-1")
            assert service.require("prop-1").status is (
                ApprovalStatus.RISK_REJECTED
            )

    def test_execution_only_reachable_from_approved(self) -> None:
        service = _service()
        service.register(
            _proposal(),
            _approved_decision(),
            mode=OperatingMode.PAPER,
            occurred_at=NOW,
        )
        with pytest.raises(ExecutionNotAuthorized):
            service.assert_executable("prop-1")
        approved = service.approve(
            "prop-1",
            actor="human",
            occurred_at=NOW,
            human_authorized=True,
        )
        assert service.assert_executable("prop-1") == approved
        with pytest.raises(ExecutionNotAuthorized):
            service.assert_executable("prop-1", mode=OperatingMode.LIVE)

    def test_register_is_idempotent_and_rejects_conflicting_inputs(self) -> None:
        store = ApprovalStore(":memory:")
        service = _service(store=store)
        decision = _approved_decision()
        first = service.register(
            _proposal(),
            decision,
            mode=OperatingMode.PAPER,
            occurred_at=NOW,
        )
        second = service.register(
            _proposal(),
            decision,
            mode=OperatingMode.PAPER,
            occurred_at=NOW,
        )
        assert second == first
        assert len(store.events("prop-1")) == 1

        changed = evaluate(make_request(entry_price=Decimal("1.1010")))
        with pytest.raises(ProposalConflict):
            service.register(
                _proposal(),
                changed,
                mode=OperatingMode.PAPER,
                occurred_at=NOW,
            )

    def test_approval_row_tamper_is_detected(self) -> None:
        store = ApprovalStore(":memory:")
        service = _service(store=store)
        service.register(
            _proposal(),
            _approved_decision(),
            mode=OperatingMode.PAPER,
            occurred_at=NOW,
        )
        store._conn.execute(
            "UPDATE trade_approvals SET status = 'APPROVED' WHERE proposal_id = 'prop-1'"
        )
        store._conn.commit()
        with pytest.raises(ApprovalTamperedError):
            store.get("prop-1")

    def test_approval_events_are_append_only(self) -> None:
        store = ApprovalStore(":memory:")
        service = _service(store=store)
        service.register(
            _proposal(),
            _approved_decision(),
            mode=OperatingMode.PAPER,
            occurred_at=NOW,
        )
        with pytest.raises(sqlite3.DatabaseError):
            store._conn.execute("UPDATE approval_events SET actor = 'attacker'")
        with pytest.raises(sqlite3.DatabaseError):
            store._conn.execute("DELETE FROM approval_events")
