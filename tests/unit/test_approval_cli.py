"""Human approval CLI, durable decisions, audit chain and proposal wiring."""
from __future__ import annotations

import io
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from aeigis.approval import (
    ApprovalStatus,
    ApprovalStore,
    TradeApprovalService,
    TradeProposalInput,
)
from aeigis.approval.cli import main
from aeigis.contracts.enums import Side, Venue
from aeigis.forward import run_paper_session
from aeigis.journal import JournalStore
from aeigis.modes import OperatingMode
from aeigis.notify import AlertDispatcher, AlertEventType, MemoryChannel
from aeigis.risk import evaluate
from tests.unit.backtest_fixtures import WIN_ROWS, signal_config, signal_dataset
from tests.unit.risk_fixtures import NOW, make_request

UTC = timezone.utc


def _run(argv, *, now=NOW, notifier=None):
    out = io.StringIO()
    err = io.StringIO()
    code = main(
        argv,
        stdout=out,
        stderr=err,
        now_provider=lambda: now,
        notifier=notifier,
    )
    return code, out.getvalue(), err.getvalue()


def _paths(tmp_path):
    return (
        str(tmp_path / "approvals.db"),
        str(tmp_path / "journal.db"),
    )


def _global_args(db: str, journal_db: str) -> list[str]:
    return ["--db", db, "--journal-db", journal_db]


def _propose_args(db: str, journal_db: str, proposal_id: str = "sample-1"):
    return _global_args(db, journal_db) + [
        "propose",
        "--symbol",
        "EUR/USD",
        "--side",
        "LONG",
        "--entry",
        "1.1000",
        "--sl",
        "1.0950",
        "--tp",
        "1.1100",
        "--size",
        "0.10",
        "--equity",
        "10000",
        "--proposal-id",
        proposal_id,
    ]


def _register_risk_rejected(db: str, journal_db: str) -> None:
    proposal = TradeProposalInput(
        proposal_id="risk-rejected",
        symbol="EUR/USD",
        venue=Venue.OANDA,
        side=Side.LONG,
        entry_price=Decimal("1.1000"),
        stop_loss=None,
        take_profit=Decimal("1.1100"),
    )
    decision = evaluate(make_request(stop_loss=None))
    assert decision.approved is False
    with ApprovalStore(db) as store, JournalStore(journal_db) as journal:
        TradeApprovalService(store, journal=journal).register(
            proposal,
            decision,
            mode=OperatingMode.PAPER,
            occurred_at=NOW,
        )


def test_pending_lists_full_detail(tmp_path) -> None:
    db, journal_db = _paths(tmp_path)
    channel = MemoryChannel()
    code, out, err = _run(
        _propose_args(db, journal_db),
        notifier=AlertDispatcher([channel]),
    )
    assert code == 0, err
    assert "PENDING_APPROVAL" in out
    assert [alert.event_type for alert in channel.alerts] == [
        AlertEventType.APPROVAL_REQUIRED
    ]

    code, out, err = _run(_global_args(db, journal_db) + ["pending"])
    assert code == 0, err
    assert "pending approval(s)" in out
    for field in (
        "proposal_id: sample-1",
        "instrument: EUR/USD",
        "side: LONG",
        "entry: 1.1000",
        "stop_loss: 1.0950",
        "take_profit: 1.1100",
        "size: 0.10",
        "r_multiple:",
        "risk_verdict: APPROVED",
        "reason:",
    ):
        assert field in out


def test_show_includes_decision_trail(tmp_path) -> None:
    db, journal_db = _paths(tmp_path)
    assert _run(_propose_args(db, journal_db))[0] == 0
    code, out, err = _run(
        _global_args(db, journal_db) + ["show", "sample-1"]
    )
    assert code == 0, err
    assert "proposal_id: sample-1" in out
    assert "decision_trail:" in out
    assert "PROPOSED" in out

    code, _, err = _run(
        _global_args(db, journal_db) + ["show", "missing"]
    )
    assert code == 1
    assert "not found" in err


def test_approve_happy_path_persists_and_audits(tmp_path) -> None:
    db, journal_db = _paths(tmp_path)
    assert _run(_propose_args(db, journal_db))[0] == 0
    code, out, err = _run(
        _global_args(db, journal_db)
        + ["approve", "sample-1", "--actor", "Alice", "--reason", "reviewed"]
    )
    assert code == 0, err
    assert "approved: sample-1 by Alice" in out

    with ApprovalStore(db) as store, JournalStore(journal_db) as journal:
        record = store.require("sample-1")
        assert record.status is ApprovalStatus.APPROVED
        assert record.decided_by == "Alice"
        assert record.decision_reason == "reviewed"
        assert record.human_authorized is True
        assert [event.action.value for event in store.events("sample-1")] == [
            "PROPOSED",
            "APPROVED",
        ]
        actions = [entry.action for entry in journal.audit_entries()]
        assert actions == ["PROPOSAL_PENDING_APPROVAL", "TRADE_APPROVED"]
        assert journal.verify_audit_chain() is True


def test_approve_is_idempotent_and_survives_restart(tmp_path) -> None:
    db, journal_db = _paths(tmp_path)
    assert _run(_propose_args(db, journal_db))[0] == 0
    args = _global_args(db, journal_db) + [
        "approve",
        "sample-1",
        "--actor",
        "Alice",
    ]
    assert _run(args)[0] == 0
    with ApprovalStore(db) as store, JournalStore(journal_db) as journal:
        first_events = len(store.events("sample-1"))
        first_audit = len(journal.audit_entries())

    code, out, err = _run(args)
    assert code == 0, err
    assert "already-decided" in out
    with ApprovalStore(db) as store, JournalStore(journal_db) as journal:
        assert len(store.events("sample-1")) == first_events
        assert len(journal.audit_entries()) == first_audit
        assert store.require("sample-1").status is ApprovalStatus.APPROVED
        assert journal.verify_audit_chain() is True

    # New process/store handles: the human decision is still there.
    code, out, err = _run(_global_args(db, journal_db) + ["pending"])
    assert code == 0, err
    assert "No pending approvals" in out
    code, out, err = _run(
        _global_args(db, journal_db) + ["show", "sample-1"]
    )
    assert code == 0, err
    assert "status: APPROVED" in out
    assert "decided_by: Alice" in out


def test_reject_happy_path_and_idempotent(tmp_path) -> None:
    db, journal_db = _paths(tmp_path)
    assert _run(_propose_args(db, journal_db))[0] == 0
    args = _global_args(db, journal_db) + [
        "reject",
        "sample-1",
        "--actor",
        "Alice",
        "--reason",
        "spread too wide",
    ]
    code, out, err = _run(args)
    assert code == 0, err
    assert "rejected: sample-1" in out
    with ApprovalStore(db) as store, JournalStore(journal_db) as journal:
        assert store.require("sample-1").status is ApprovalStatus.REJECTED
        assert [event.action.value for event in store.events("sample-1")] == [
            "PROPOSED",
            "REJECTED",
        ]
        actions = [entry.action for entry in journal.audit_entries()]
        assert "TRADE_REJECTED_BY_HUMAN" in actions
        assert journal.verify_audit_chain() is True

    code, out, err = _run(args)
    assert code == 0, err
    assert "already-decided" in out
    with ApprovalStore(db) as store:
        assert [event.action.value for event in store.events("sample-1")] == [
            "PROPOSED",
            "REJECTED",
        ]


def test_reject_requires_reason_and_human_actor(tmp_path) -> None:
    db, journal_db = _paths(tmp_path)
    assert _run(_propose_args(db, journal_db))[0] == 0
    code, _, err = _run(
        _global_args(db, journal_db)
        + ["reject", "sample-1", "--actor", "Alice", "--reason", "   "]
    )
    assert code == 1
    assert "reason" in err
    code, _, err = _run(
        _global_args(db, journal_db)
        + ["approve", "sample-1", "--actor", "   "]
    )
    assert code == 1
    assert "actor" in err
    code, _, err = _run(
        _global_args(db, journal_db)
        + ["approve", "sample-1", "--actor", "system"]
    )
    assert code == 1
    assert "human" in err
    with ApprovalStore(db) as store:
        assert store.require("sample-1").status is ApprovalStatus.PENDING_APPROVAL


def test_risk_rejected_can_never_be_approved(tmp_path) -> None:
    db, journal_db = _paths(tmp_path)
    _register_risk_rejected(db, journal_db)
    code, out, err = _run(
        _global_args(db, journal_db)
        + ["approve", "risk-rejected", "--actor", "Alice"]
    )
    assert code == 1
    assert out == ""
    assert "risk engine" in err and "never be approved" in err
    with ApprovalStore(db) as store, JournalStore(journal_db) as journal:
        assert store.require("risk-rejected").status is ApprovalStatus.RISK_REJECTED
        assert [event.action.value for event in store.events("risk-rejected")] == [
            "RISK_REJECTED"
        ]
        assert [
            entry.action for entry in journal.audit_entries()
        ] == ["PROPOSAL_RISK_REJECTED"]
        assert journal.verify_audit_chain() is True


def test_approve_after_human_reject_is_refused(tmp_path) -> None:
    db, journal_db = _paths(tmp_path)
    assert _run(_propose_args(db, journal_db))[0] == 0
    assert (
        _run(
            _global_args(db, journal_db)
            + [
                "reject",
                "sample-1",
                "--actor",
                "Alice",
                "--reason",
                "no",
            ]
        )[0]
        == 0
    )
    code, _, err = _run(
        _global_args(db, journal_db)
        + ["approve", "sample-1", "--actor", "Bob"]
    )
    assert code == 1
    assert "already rejected" in err
    with ApprovalStore(db) as store:
        assert store.require("sample-1").status is ApprovalStatus.REJECTED


def test_forward_paper_path_records_pending_proposal() -> None:
    channel = MemoryChannel()
    with ApprovalStore(":memory:") as store, JournalStore(
        ":memory:"
    ) as journal:
        service = TradeApprovalService(
            store, journal=journal, notifier=AlertDispatcher([channel])
        )
        result = run_paper_session(
            signal_dataset(m5_rows=WIN_ROWS),
            signal_config(),
            session_id="fixed",
            approval_service=service,
        )
        assert result.signals
        signal = result.signals[0]
        pending = service.pending()
        assert [record.proposal_id for record in pending] == [
            signal.proposal_id
        ]
        record = pending[0]
        assert record.status is ApprovalStatus.PENDING_APPROVAL
        assert record.risk_approved is True
        assert record.volume is not None and record.volume > 0
        assert record.rr is not None
        events = store.events(signal.proposal_id)
        assert [event.action.value for event in events] == ["PROPOSED"]
        assert events[0].payload["rationale"] == list(signal.rationale)
        assert AlertEventType.APPROVAL_REQUIRED in [
            alert.event_type for alert in channel.alerts
        ]
        assert journal.verify_audit_chain() is True


@pytest.mark.parametrize("bad_size", ["0", "0.10005"])
def test_propose_rejects_invalid_demo_size(tmp_path, bad_size) -> None:
    db, journal_db = _paths(tmp_path)
    args = _global_args(db, journal_db) + [
        "propose",
        "--symbol",
        "EUR/USD",
        "--side",
        "LONG",
        "--entry",
        "1.1000",
        "--sl",
        "1.0950",
        "--tp",
        "1.1100",
        "--size",
        bad_size,
    ]
    code, _, err = _run(args)
    assert code == 1
    assert "size" in err
