"""Human per-trade approval workflow (Phase 9, P0-2; PROJECT_SPEC §8).

The risk engine remains the sole approval authority. This service never
auto-approves anything: every APPROVE/REJECT transition requires an explicit
human actor and ``human_authorized=True``.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from aeigis.approval.models import (
    ApprovalAction,
    ApprovalAlreadyDecided,
    ApprovalCancelled,
    ApprovalEvent,
    ApprovalNotFound,
    ApprovalRecord,
    ApprovalStatus,
    ExecutionNotAuthorized,
    HumanApprovalRequired,
    RiskRejectedCannotBeApproved,
    TradeProposalInput,
)
from aeigis.approval.store import ApprovalStore
from aeigis.contracts.timestamps import ensure_utc
from aeigis.journal.models import AuditRecord
from aeigis.journal.store import JournalStore
from aeigis.modes.models import OperatingMode
from aeigis.notify.dispatcher import AlertDispatcher
from aeigis.notify.models import AlertEventType, AlertSeverity
from aeigis.risk.models import RiskDecision
from aeigis.riskstate.store import RiskStateStore

_AUTOMATED_ACTORS = frozenset(
    {"system", "engine", "ai", "bot", "automation", "auto", "cron"}
)
_AUTOMATED_PREFIXES = ("system:", "ai:", "engine:", "bot:", "auto:")


def _is_human(actor: str) -> bool:
    text = actor.strip().lower()
    if not text or text in _AUTOMATED_ACTORS:
        return False
    if text.startswith(_AUTOMATED_PREFIXES):
        return False
    tokens = set(re.split(r"[^a-z0-9]+", text))
    return not (tokens & _AUTOMATED_ACTORS)


class TradeApprovalService:
    def __init__(
        self,
        store: ApprovalStore,
        *,
        journal: Optional[JournalStore] = None,
        notifier: Optional[AlertDispatcher] = None,
        risk_state: Optional[RiskStateStore] = None,
        state_key: str = "default",
        actor: str = "approval-workflow",
    ) -> None:
        self._store = store
        self._journal = journal
        self._notifier = notifier
        self._risk_state = risk_state
        self._state_key = state_key
        self._actor = actor

    @property
    def store(self) -> ApprovalStore:
        return self._store

    def get(self, proposal_id: str) -> Optional[ApprovalRecord]:
        return self._store.get(proposal_id)

    def require(self, proposal_id: str) -> ApprovalRecord:
        return self._store.require(proposal_id)

    def pending(self) -> list[ApprovalRecord]:
        return self._store.list_by_status(ApprovalStatus.PENDING_APPROVAL)

    def _audit(
        self,
        *,
        occurred_at: datetime,
        actor: str,
        action: str,
        proposal_id: str,
        payload: dict[str, Any],
    ) -> None:
        if self._journal is None:
            return
        self._journal.append_audit(
            AuditRecord(
                ts=occurred_at,
                actor=actor,
                action=action,
                entity="trade_approval",
                entity_id=proposal_id,
                payload=payload,
            )
        )

    def _notify(
        self,
        event_type: AlertEventType,
        *,
        occurred_at: datetime,
        message: str,
        record: ApprovalRecord,
        severity: AlertSeverity = AlertSeverity.INFO,
        extra: Optional[dict[str, Any]] = None,
    ) -> None:
        if self._notifier is None:
            return
        data = {
            "proposal_id": record.proposal_id,
            "status": record.status.value,
            "mode": record.mode.value,
            "symbol": record.symbol,
            "side": record.side.value,
            "entry_price": str(record.entry_price),
            "stop_loss": None if record.stop_loss is None else str(record.stop_loss),
            "take_profit": (
                None if record.take_profit is None else str(record.take_profit)
            ),
            "volume": None if record.volume is None else str(record.volume),
            "rr": None if record.rr is None else str(record.rr),
            "risk_input_hash": record.risk_input_hash,
        }
        if extra:
            data.update(extra)
        self._notifier.notify(
            event_type,
            occurred_at=occurred_at,
            message=message,
            severity=severity,
            symbol=record.symbol,
            data=data,
        )

    def _counter(
        self,
        field: str,
        session_id: Optional[str],
        occurred_at: datetime,
    ) -> None:
        if self._risk_state is None or session_id is None:
            return
        self._risk_state.increment_session_counter(
            self._state_key,
            session_id,
            field,
            updated_at=occurred_at,
        )

    def register(
        self,
        proposal: TradeProposalInput,
        decision: RiskDecision,
        *,
        mode: OperatingMode,
        occurred_at: datetime,
        submitted_by: str = "proposal-engine",
        session_id: Optional[str] = None,
        payload: Optional[dict[str, Any]] = None,
    ) -> ApprovalRecord:
        """Record a risk verdict and open the human approval step when approved."""
        moment = ensure_utc(occurred_at)
        if decision.symbol != proposal.symbol or decision.side is not proposal.side:
            raise ValueError("risk decision does not match the proposal")
        existing = self._store.get(proposal.proposal_id)
        if existing is not None:
            if existing.risk_input_hash != decision.input_hash:
                from aeigis.approval.models import ProposalConflict

                raise ProposalConflict(
                    f"proposal {proposal.proposal_id!r} already registered with "
                    "different risk inputs"
                )
            return existing

        status = (
            ApprovalStatus.PENDING_APPROVAL
            if decision.approved
            else ApprovalStatus.RISK_REJECTED
        )
        record = ApprovalRecord(
            proposal_id=proposal.proposal_id,
            status=status,
            mode=mode,
            symbol=proposal.symbol,
            venue=proposal.venue,
            side=proposal.side,
            entry_price=proposal.entry_price,
            stop_loss=proposal.stop_loss,
            take_profit=proposal.take_profit,
            volume=decision.final_volume,
            monetary_risk=decision.monetary_risk,
            rr=decision.effective_rr,
            risk_approved=decision.approved,
            risk_input_hash=decision.input_hash,
            risk_config_hash=decision.config_hash,
            risk_verdict=decision.model_dump(mode="json"),
            created_at=moment,
            updated_at=moment,
            submitted_by=submitted_by,
            data_reference=proposal.data_reference,
            strategy_version=proposal.strategy_version,
            config_hash=proposal.config_hash,
        )
        stored, inserted = self._store.insert(record)
        if not inserted:
            return stored

        action = (
            ApprovalAction.PROPOSED
            if decision.approved
            else ApprovalAction.RISK_REJECTED
        )
        event_payload = {
            "risk_input_hash": decision.input_hash,
            "risk_config_hash": decision.config_hash,
            "risk_approved": decision.approved,
            "rationale": list(proposal.rationale),
        }
        if payload:
            event_payload.update(payload)
        self._store.append_event(
            ApprovalEvent(
                event_id=0,
                proposal_id=proposal.proposal_id,
                occurred_at=moment,
                action=action,
                previous_status=None,
                new_status=status,
                actor=submitted_by,
                human_authorized=False,
                reason="risk verdict recorded",
                payload=event_payload,
            )
        )
        self._audit(
            occurred_at=moment,
            actor=submitted_by,
            action=(
                "PROPOSAL_PENDING_APPROVAL"
                if decision.approved
                else "PROPOSAL_RISK_REJECTED"
            ),
            proposal_id=proposal.proposal_id,
            payload={
                "status": status.value,
                "mode": mode.value,
                "risk_input_hash": decision.input_hash,
                "risk_config_hash": decision.config_hash,
                "risk_approved": decision.approved,
            },
        )
        self._counter("proposals", session_id, moment)
        if decision.approved:
            self._notify(
                AlertEventType.APPROVAL_REQUIRED,
                occurred_at=moment,
                message=(
                    f"human approval required for {proposal.symbol} "
                    f"{proposal.side.value}"
                ),
                record=stored,
                severity=AlertSeverity.WARNING,
            )
        else:
            self._counter("rejected", session_id, moment)
            self._notify(
                AlertEventType.TRADE_REJECTED,
                occurred_at=moment,
                message=(
                    f"risk engine rejected {proposal.symbol} "
                    f"{proposal.side.value}"
                ),
                record=stored,
                severity=AlertSeverity.WARNING,
                extra={"failed_checks": list(decision.failed_checks)},
            )
        return stored

    @staticmethod
    def _require_human(actor: str, human_authorized: bool) -> None:
        if not human_authorized:
            raise HumanApprovalRequired(
                "approval/rejection requires an explicit human authorization event"
            )
        if not _is_human(actor):
            raise HumanApprovalRequired(
                "approval/rejection must be performed by a human actor"
            )

    def approve(
        self,
        proposal_id: str,
        *,
        actor: str,
        occurred_at: datetime,
        reason: str = "",
        human_authorized: bool = False,
        session_id: Optional[str] = None,
    ) -> ApprovalRecord:
        record = self._store.require(proposal_id)
        if record.status is ApprovalStatus.APPROVED:
            return record
        if record.status is ApprovalStatus.RISK_REJECTED:
            raise RiskRejectedCannotBeApproved(
                f"proposal {proposal_id!r} was rejected by risk and can never be approved"
            )
        if record.status is ApprovalStatus.REJECTED:
            raise ApprovalAlreadyDecided(
                f"proposal {proposal_id!r} was already rejected by a human"
            )
        if record.status is ApprovalStatus.CANCELLED:
            raise ApprovalCancelled(f"proposal {proposal_id!r} was cancelled")
        self._require_human(actor, human_authorized)
        moment = ensure_utc(occurred_at)
        updated = self._store.transition(
            proposal_id,
            expected_status=ApprovalStatus.PENDING_APPROVAL,
            new_status=ApprovalStatus.APPROVED,
            occurred_at=moment,
            decided_by=actor.strip(),
            decision_reason=reason,
            human_authorized=True,
        )
        self._store.append_event(
            ApprovalEvent(
                event_id=0,
                proposal_id=proposal_id,
                occurred_at=moment,
                action=ApprovalAction.APPROVED,
                previous_status=ApprovalStatus.PENDING_APPROVAL,
                new_status=ApprovalStatus.APPROVED,
                actor=actor.strip(),
                human_authorized=True,
                reason=reason,
                payload={"risk_input_hash": record.risk_input_hash},
            )
        )
        self._audit(
            occurred_at=moment,
            actor=actor.strip(),
            action="TRADE_APPROVED",
            proposal_id=proposal_id,
            payload={
                "status": ApprovalStatus.APPROVED.value,
                "risk_input_hash": record.risk_input_hash,
                "risk_config_hash": record.risk_config_hash,
                "reason": reason,
            },
        )
        self._counter("approved", session_id, moment)
        self._notify(
            AlertEventType.TRADE_APPROVED,
            occurred_at=moment,
            message=f"trade approved for {updated.symbol} {updated.side.value}",
            record=updated,
            severity=AlertSeverity.INFO,
            extra={"actor": actor.strip(), "reason": reason},
        )
        return updated

    def reject(
        self,
        proposal_id: str,
        *,
        actor: str,
        occurred_at: datetime,
        reason: str,
        human_authorized: bool = False,
        session_id: Optional[str] = None,
    ) -> ApprovalRecord:
        record = self._store.require(proposal_id)
        if record.status in (ApprovalStatus.REJECTED, ApprovalStatus.RISK_REJECTED):
            return record
        if record.status is ApprovalStatus.APPROVED:
            raise ApprovalAlreadyDecided(
                f"proposal {proposal_id!r} was already approved"
            )
        if record.status is ApprovalStatus.CANCELLED:
            raise ApprovalCancelled(f"proposal {proposal_id!r} was cancelled")
        self._require_human(actor, human_authorized)
        moment = ensure_utc(occurred_at)
        updated = self._store.transition(
            proposal_id,
            expected_status=ApprovalStatus.PENDING_APPROVAL,
            new_status=ApprovalStatus.REJECTED,
            occurred_at=moment,
            decided_by=actor.strip(),
            decision_reason=reason,
            human_authorized=True,
        )
        self._store.append_event(
            ApprovalEvent(
                event_id=0,
                proposal_id=proposal_id,
                occurred_at=moment,
                action=ApprovalAction.REJECTED,
                previous_status=ApprovalStatus.PENDING_APPROVAL,
                new_status=ApprovalStatus.REJECTED,
                actor=actor.strip(),
                human_authorized=True,
                reason=reason,
                payload={"risk_input_hash": record.risk_input_hash},
            )
        )
        self._audit(
            occurred_at=moment,
            actor=actor.strip(),
            action="TRADE_REJECTED_BY_HUMAN",
            proposal_id=proposal_id,
            payload={
                "status": ApprovalStatus.REJECTED.value,
                "risk_input_hash": record.risk_input_hash,
                "reason": reason,
            },
        )
        self._counter("rejected", session_id, moment)
        self._notify(
            AlertEventType.TRADE_REJECTED,
            occurred_at=moment,
            message=f"trade rejected for {updated.symbol} {updated.side.value}",
            record=updated,
            severity=AlertSeverity.WARNING,
            extra={"actor": actor.strip(), "reason": reason},
        )
        return updated

    def cancel(
        self,
        proposal_id: str,
        *,
        actor: str,
        occurred_at: datetime,
        reason: str,
    ) -> ApprovalRecord:
        record = self._store.require(proposal_id)
        if record.status in (
            ApprovalStatus.APPROVED,
            ApprovalStatus.REJECTED,
            ApprovalStatus.RISK_REJECTED,
            ApprovalStatus.CANCELLED,
        ):
            return record
        moment = ensure_utc(occurred_at)
        updated = self._store.transition(
            proposal_id,
            expected_status=ApprovalStatus.PENDING_APPROVAL,
            new_status=ApprovalStatus.CANCELLED,
            occurred_at=moment,
            decided_by=actor.strip(),
            decision_reason=reason,
            human_authorized=False,
        )
        self._store.append_event(
            ApprovalEvent(
                event_id=0,
                proposal_id=proposal_id,
                occurred_at=moment,
                action=ApprovalAction.CANCELLED,
                previous_status=ApprovalStatus.PENDING_APPROVAL,
                new_status=ApprovalStatus.CANCELLED,
                actor=actor.strip(),
                human_authorized=False,
                reason=reason,
                payload={},
            )
        )
        self._audit(
            occurred_at=moment,
            actor=actor.strip(),
            action="PROPOSAL_CANCELLED",
            proposal_id=proposal_id,
            payload={"reason": reason},
        )
        return updated

    def assert_executable(
        self,
        proposal_id: str,
        *,
        mode: Optional[OperatingMode] = None,
    ) -> ApprovalRecord:
        """Return the APPROVED record or raise. Execution is only reachable here."""
        record = self._store.get(proposal_id)
        if record is None:
            raise ApprovalNotFound(f"proposal {proposal_id!r} not found")
        if record.status is ApprovalStatus.RISK_REJECTED:
            raise RiskRejectedCannotBeApproved(
                f"proposal {proposal_id!r} was risk-rejected"
            )
        if record.status is not ApprovalStatus.APPROVED or not record.risk_approved:
            raise ExecutionNotAuthorized(
                f"proposal {proposal_id!r} is {record.status.value}, not APPROVED"
            )
        if mode is OperatingMode.LIVE and record.mode is not OperatingMode.LIVE:
            raise ExecutionNotAuthorized(
                "LIVE execution requires a LIVE-mode approval record"
            )
        return record
