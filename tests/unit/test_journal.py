"""Journal/audit traceability, idempotency and optional Notion (P0-6)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from aeigis.journal import (
    AuditRecord,
    JournalDecision,
    JournalEntry,
    JournalStore,
    JournalWriter,
    NotionSyncResult,
    NotionSyncStatus,
)
from aeigis.risk import evaluate
from tests.unit.risk_fixtures import make_request

UTC = timezone.utc
NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)


def _entry(entry_id: str = "entry-1") -> JournalEntry:
    decision = evaluate(make_request())
    return JournalEntry(
        entry_id=entry_id,
        created_at=NOW,
        proposal_id="prop-1",
        trade_id="trade-1",
        instrument="EUR/USD",
        market_type="FX",
        mode="PAPER",
        classification="FORWARD",
        h4_bias="BULLISH",
        m15_bos={"event_id": "bos-1", "time": NOW.isoformat()},
        ob_high=Decimal("1.0995"),
        ob_low=Decimal("1.0985"),
        ob_status="FRESH",
        m5_confirmation="rejection+micro_bos",
        entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
        volume=Decimal("0.10"),
        risk_pct=Decimal("0.5"),
        rr=Decimal("2.0"),
        costs={"spread": "0.0002", "commission": "2.0"},
        outcome="OPEN",
        screenshots=("chart://m5",),
        reason="BOS -> OB retest -> M5 confirmation",
        risk_verdict=decision.model_dump(mode="json"),
        risk_input_hash=decision.input_hash,
        risk_config_hash=decision.config_hash,
        strategy_version="smc-1.0.0",
        config_hash="cfg-hash",
        data_reference="candles:OANDA:EUR/USD:H4/M15/M5@2026-06-01T12:00Z",
        decision="APPROVED",
    )


class RecordingNotion:
    def __init__(self) -> None:
        self.synced: list[str] = []

    @property
    def enabled(self) -> bool:
        return True

    def sync(self, entry: JournalEntry) -> NotionSyncResult:
        self.synced.append(entry.entry_id)
        return NotionSyncResult(
            status=NotionSyncStatus.SYNCED, external_id="notion-page-1"
        )


class FailingNotion:
    @property
    def enabled(self) -> bool:
        return True

    def sync(self, entry: JournalEntry) -> NotionSyncResult:
        raise RuntimeError("notion unavailable")


def test_decision_and_trade_are_fully_traceable() -> None:
    with JournalStore(":memory:") as store:
        writer = JournalWriter(store)
        entry = _entry()
        assert writer.record_entry(entry) is True
        decision = evaluate(make_request())
        trace = writer.record_risk_decision(
            decision,
            proposal_id="prop-1",
            occurred_at=NOW,
            data_reference=entry.data_reference,
            strategy_version=entry.strategy_version,
            config_hash=entry.config_hash,
            decision_id="dec-1",
            trade_id="trade-1",
            entry_id=entry.entry_id,
            payload={"setup": "SMC-1"},
        )

        stored_entry = store.get_entry("entry-1")
        assert stored_entry is not None
        assert stored_entry.data_reference == entry.data_reference
        assert stored_entry.strategy_version == "smc-1.0.0"
        assert stored_entry.config_hash == "cfg-hash"
        assert stored_entry.risk_verdict["input_hash"] == decision.input_hash
        assert stored_entry.decision == "APPROVED"

        stored_decision = store.get_decision("dec-1")
        assert stored_decision is not None
        assert stored_decision.proposal_id == "prop-1"
        assert stored_decision.trade_id == "trade-1"
        assert stored_decision.entry_id == "entry-1"
        assert stored_decision.data_reference == entry.data_reference
        assert stored_decision.config_hash == entry.config_hash
        assert stored_decision.risk_input_hash == decision.input_hash
        assert stored_decision.risk_config_hash == decision.config_hash
        assert stored_decision.decision == decision.outcome.value
        assert stored_decision.risk_verdict["approved"] is True
        service_trace = store.trace_proposal("prop-1")
        assert len(service_trace) == 1
        assert store.counts() == {
            "journal_entries": 1,
            "decisions": 1,
            "audit": 2,
        }
        assert store.verify_audit_chain() is True


def test_journal_and_decision_writes_are_idempotent() -> None:
    with JournalStore(":memory:") as store:
        writer = JournalWriter(store)
        entry = _entry()
        assert writer.record_entry(entry) is True
        assert writer.record_entry(entry) is False
        assert store.counts()["journal_entries"] == 1
        assert store.counts()["audit"] == 1

        decision = evaluate(make_request())
        trace = JournalDecision(
            decision_id="dec-1",
            occurred_at=NOW,
            proposal_id="prop-1",
            decision=decision.outcome.value,
            data_reference=entry.data_reference,
            strategy_version=entry.strategy_version,
            config_hash=entry.config_hash,
            risk_verdict=decision.model_dump(mode="json"),
            risk_input_hash=decision.input_hash,
            risk_config_hash=decision.config_hash,
        )
        assert writer.record_decision(trace) is True
        assert writer.record_decision(trace) is False
        assert store.counts()["decisions"] == 1
        assert store.counts()["audit"] == 2
        assert store.verify_audit_chain() is True


def test_audit_log_is_append_only_and_hash_chained() -> None:
    with JournalStore(":memory:") as store:
        writer = JournalWriter(store)
        writer.record_entry(_entry())
        assert store.verify_audit_chain() is True
        with pytest.raises(sqlite3.DatabaseError):
            store._conn.execute("UPDATE audit_log SET actor = 'attacker'")
        with pytest.raises(sqlite3.DatabaseError):
            store._conn.execute("DELETE FROM audit_log")

        # A forged insert (which the trigger does not block) breaks the chain.
        store._conn.execute(
            """
            INSERT INTO audit_log (
                ts, actor, action, entity, entity_id, payload_json,
                prev_hash, record_hash
            ) VALUES ('2026-06-01T12:00:00+00:00', 'forger', 'X', 'y', 'z',
                      '{}', 'GENESIS', 'bad-hash')
            """
        )
        store._conn.commit()
        assert store.verify_audit_chain() is False


def test_notion_is_optional_and_non_blocking() -> None:
    with JournalStore(":memory:") as store:
        writer = JournalWriter(store)  # default Null adapter
        writer.record_entry(_entry())
        skipped = writer.sync_to_notion("entry-1", now=NOW)
        assert skipped.status is NotionSyncStatus.SKIPPED
        assert store.get_entry("entry-1").notion_synced_at is None

        missing = writer.sync_to_notion("does-not-exist", now=NOW)
        assert missing.status is NotionSyncStatus.FAILED

        failing_writer = JournalWriter(store, notion=FailingNotion())
        failed = failing_writer.sync_to_notion("entry-1", now=NOW)
        assert failed.status is NotionSyncStatus.FAILED
        assert "RuntimeError" in failed.detail
        assert store.get_entry("entry-1").notion_synced_at is None

        notion = RecordingNotion()
        ok_writer = JournalWriter(store, notion=notion)
        synced = ok_writer.sync_to_notion("entry-1", now=NOW)
        assert synced.status is NotionSyncStatus.SYNCED
        assert notion.synced == ["entry-1"]
        assert store.get_entry("entry-1").notion_synced_at == NOW


def test_audit_record_helper_preserves_payload() -> None:
    with JournalStore(":memory:") as store:
        entry = store.append_audit(
            AuditRecord(
                ts=NOW,
                actor="operator",
                action="KILL_SWITCH_ENGAGED",
                entity="kill_switch",
                entity_id="1",
                payload={"reason": "drill"},
            )
        )
        assert entry.audit_id == 1
        assert entry.prev_hash == "GENESIS"
        assert store.audit_entries()[0].payload == {"reason": "drill"}
        assert store.verify_audit_chain() is True
