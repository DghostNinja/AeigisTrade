"""Journal writer with idempotent writes and optional Notion sync (P0-6).

Every write appends an audit record. Journal and decision rows are keyed by
stable ids so a retry after a crash never duplicates a decision or trade.
Notion sync is optional and never raises: failures are returned to the caller
and local journaling is unaffected.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from aeigis.contracts.timestamps import ensure_utc
from aeigis.journal.models import (
    AuditRecord,
    JournalDecision,
    JournalEntry,
)
from aeigis.journal.notion import (
    NotionAdapter,
    NotionSyncResult,
    NotionSyncStatus,
    NullNotionAdapter,
)
from aeigis.journal.store import JournalStore
from aeigis.risk.models import RiskDecision


class JournalWriter:
    def __init__(
        self,
        store: JournalStore,
        *,
        notion: Optional[NotionAdapter] = None,
        actor: str = "journal",
    ) -> None:
        self._store = store
        self._notion = notion or NullNotionAdapter()
        self._actor = actor

    @property
    def store(self) -> JournalStore:
        return self._store

    def record_entry(self, entry: JournalEntry) -> bool:
        inserted = self._store.insert_entry(entry)
        if inserted:
            self._store.append_audit(
                AuditRecord(
                    ts=entry.created_at,
                    actor=self._actor,
                    action="JOURNAL_ENTRY_WRITTEN",
                    entity="journal_entry",
                    entity_id=entry.entry_id,
                    payload={
                        "proposal_id": entry.proposal_id,
                        "trade_id": entry.trade_id,
                        "decision": entry.decision,
                        "data_reference": entry.data_reference,
                        "strategy_version": entry.strategy_version,
                        "config_hash": entry.config_hash,
                        "risk_input_hash": entry.risk_input_hash,
                        "risk_config_hash": entry.risk_config_hash,
                    },
                )
            )
        return inserted

    def record_decision(self, decision: JournalDecision) -> bool:
        inserted = self._store.insert_decision(decision)
        if inserted:
            self._store.append_audit(
                AuditRecord(
                    ts=decision.occurred_at,
                    actor=self._actor,
                    action="DECISION_RECORDED",
                    entity="decision",
                    entity_id=decision.decision_id,
                    payload={
                        "proposal_id": decision.proposal_id,
                        "decision": decision.decision,
                        "data_reference": decision.data_reference,
                        "strategy_version": decision.strategy_version,
                        "config_hash": decision.config_hash,
                        "risk_input_hash": decision.risk_input_hash,
                        "risk_config_hash": decision.risk_config_hash,
                    },
                )
            )
        return inserted

    def record_risk_decision(
        self,
        decision: RiskDecision,
        *,
        proposal_id: str,
        occurred_at: datetime,
        data_reference: str,
        strategy_version: str,
        config_hash: str,
        decision_id: Optional[str] = None,
        trade_id: Optional[str] = None,
        entry_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> JournalDecision:
        """Persist the authoritative risk verdict together with its inputs."""
        trace = JournalDecision(
            decision_id=decision_id
            or f"{proposal_id}:{decision.input_hash[:16]}",
            occurred_at=occurred_at,
            proposal_id=proposal_id,
            trade_id=trade_id,
            entry_id=entry_id,
            decision=decision.outcome.value,
            data_reference=data_reference,
            strategy_version=strategy_version,
            config_hash=config_hash,
            risk_verdict=decision.model_dump(mode="json"),
            risk_input_hash=decision.input_hash,
            risk_config_hash=decision.config_hash,
            actor="risk-engine",
            payload=payload or {},
        )
        self.record_decision(trace)
        return trace

    def sync_to_notion(
        self, entry_id: str, *, now: datetime
    ) -> NotionSyncResult:
        """Best-effort Notion sync. Never raises and never blocks local journaling."""
        moment = ensure_utc(now)
        try:
            entry = self._store.get_entry(entry_id)
            if entry is None:
                return NotionSyncResult(
                    status=NotionSyncStatus.FAILED,
                    detail=f"journal entry {entry_id!r} not found",
                )
            if not getattr(self._notion, "enabled", False):
                return NotionSyncResult(
                    status=NotionSyncStatus.SKIPPED,
                    detail="Notion integration is not configured",
                )
            result = self._notion.sync(entry)
            if not isinstance(result, NotionSyncResult):
                return NotionSyncResult(
                    status=NotionSyncStatus.FAILED,
                    detail="Notion adapter returned an invalid result",
                )
            if result.status is NotionSyncStatus.SYNCED:
                self._store.mark_notion_synced(entry_id, moment)
            return result
        except Exception as exc:  # noqa: BLE001 - Notion must never block trading
            return NotionSyncResult(
                status=NotionSyncStatus.FAILED,
                detail=f"Notion sync failed: {type(exc).__name__}",
            )
