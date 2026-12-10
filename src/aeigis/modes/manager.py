"""Operating-mode manager with durable, audited LIVE escalation (P0-2)."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Optional, Sequence

from aeigis.contracts.timestamps import ensure_utc
from aeigis.journal.models import AuditRecord
from aeigis.journal.store import JournalStore
from aeigis.modes.models import (
    LiveAuthorizationRequired,
    LiveModeDisabled,
    ModeConfig,
    ModeEvent,
    ModeStatus,
    ModeTransitionDenied,
    OperatingMode,
)
from aeigis.riskstate.store import RiskStateStore

_AUTOMATED_ACTOR_PREFIXES = ("system:", "ai:", "engine:", "bot:", "auto:")
_AUTOMATED_ACTORS = frozenset(
    {"system", "engine", "ai", "bot", "automation", "auto", "cron"}
)


def _event_from_row(row: dict) -> ModeEvent:
    return ModeEvent(
        event_id=int(row["id"]),
        state_key=row["state_key"],
        occurred_at=row["occurred_at"],
        actor=row["actor"],
        reason=row["reason"],
        from_mode=OperatingMode(row["from_mode"]),
        to_mode=OperatingMode(row["to_mode"]),
        human_authorized=bool(row["human_authorized"]),
        config_reference=row["config_reference"],
        payload=row["payload"],
    )


def _is_human_actor(actor: str) -> bool:
    text = actor.strip().lower()
    if not text or text in _AUTOMATED_ACTORS:
        return False
    if text.startswith(_AUTOMATED_ACTOR_PREFIXES):
        return False
    tokens = set(re.split(r"[^a-z0-9]+", text))
    return not (tokens & _AUTOMATED_ACTORS)


class ModeManager:
    """Persist and enforce RESEARCH / PAPER / LIVE transitions.

    State is stored in the durable ``risk_state`` database. Every transition is
    appended to the risk-state event log and, when a journal is supplied, to the
    hash-chained audit log.
    """

    def __init__(
        self,
        store: RiskStateStore,
        *,
        config: Optional[ModeConfig] = None,
        journal: Optional[JournalStore] = None,
        state_key: str = "default",
    ) -> None:
        self._store = store
        self._config = config or ModeConfig()
        self._journal = journal
        self._state_key = state_key

    @property
    def config(self) -> ModeConfig:
        return self._config

    @property
    def state_key(self) -> str:
        return self._state_key

    def current_mode(self) -> OperatingMode:
        return OperatingMode(self._store.current_mode(self._state_key))

    def is_live(self) -> bool:
        return self.current_mode() is OperatingMode.LIVE

    def status(self) -> ModeStatus:
        current = self.current_mode()
        last_row = self._store.last_mode_event_row(self._state_key)
        last_event = None if last_row is None else _event_from_row(last_row)
        live_event = None
        for row in reversed(self._store.mode_event_rows(self._state_key)):
            if row["to_mode"] == OperatingMode.LIVE.value:
                live_event = _event_from_row(row)
                break
        live_authorized = (
            current is OperatingMode.LIVE
            and live_event is not None
            and live_event.human_authorized
        )
        return ModeStatus(
            state_key=self._state_key,
            mode=current,
            live_enabled_by_config=self._config.live_enabled,
            live_authorized=live_authorized,
            per_trade_approval_required=self._config.require_per_trade_approval,
            last_event=last_event,
            live_authorization=live_event,
        )

    def _audit(
        self,
        *,
        occurred_at: datetime,
        actor: str,
        action: str,
        to_mode: OperatingMode,
        payload: dict,
    ) -> None:
        if self._journal is None:
            return
        self._journal.append_audit(
            AuditRecord(
                ts=occurred_at,
                actor=actor,
                action=action,
                entity="operating_mode",
                entity_id=f"{self._state_key}:{to_mode.value}",
                payload=payload,
            )
        )

    def _transition(
        self,
        *,
        to_mode: OperatingMode,
        actor: str,
        reason: str,
        occurred_at: datetime,
        human_authorized: bool,
        action: str,
    ) -> ModeStatus:
        moment = ensure_utc(occurred_at)
        current = self.current_mode()
        if current is to_mode:
            return self.status()
        event = self._store.append_mode_event(
            state_key=self._state_key,
            occurred_at=moment,
            actor=actor,
            reason=reason,
            from_mode=current.value,
            to_mode=to_mode.value,
            human_authorized=human_authorized,
            config_reference=self._config.config_reference,
        )
        self._audit(
            occurred_at=moment,
            actor=actor,
            action=action,
            to_mode=to_mode,
            payload={
                "from_mode": current.value,
                "to_mode": to_mode.value,
                "human_authorized": human_authorized,
                "reason": reason,
                "config_reference": self._config.config_reference,
                "mode_event_id": event["id"],
            },
        )
        return self.status()

    def enter_research(
        self, *, actor: str, reason: str, occurred_at: datetime
    ) -> ModeStatus:
        return self._transition(
            to_mode=OperatingMode.RESEARCH,
            actor=actor,
            reason=reason,
            occurred_at=occurred_at,
            human_authorized=False,
            action="MODE_CHANGED",
        )

    def enter_paper(
        self, *, actor: str, reason: str, occurred_at: datetime
    ) -> ModeStatus:
        return self._transition(
            to_mode=OperatingMode.PAPER,
            actor=actor,
            reason=reason,
            occurred_at=occurred_at,
            human_authorized=False,
            action="MODE_CHANGED",
        )

    def enter_live(
        self,
        *,
        actor: str,
        reason: str,
        occurred_at: datetime,
        human_authorized: bool = False,
    ) -> ModeStatus:
        """Escalate to LIVE. Requires explicit config *and* human authorization."""
        if not self._config.live_enabled:
            raise LiveModeDisabled(
                "LIVE requires an explicit configuration change "
                "(ModeConfig.live_enabled=True)"
            )
        if self._config.require_live_human_authorization:
            if not human_authorized:
                raise LiveAuthorizationRequired(
                    "LIVE requires a recorded human authorization event"
                )
            if not _is_human_actor(actor):
                raise LiveAuthorizationRequired(
                    "LIVE authorization must come from a human actor"
                )
        return self._transition(
            to_mode=OperatingMode.LIVE,
            actor=actor,
            reason=reason,
            occurred_at=occurred_at,
            human_authorized=True,
            action="LIVE_MODE_AUTHORIZED",
        )

    def require_mode(self, *allowed: OperatingMode) -> OperatingMode:
        current = self.current_mode()
        if current not in tuple(allowed):
            names = ", ".join(mode.value for mode in allowed)
            raise ModeTransitionDenied(
                f"mode {current.value} is not permitted; required one of {names}"
            )
        return current

    def require_live(self) -> OperatingMode:
        return self.require_mode(OperatingMode.LIVE)

    def require_paper_or_live(self) -> OperatingMode:
        return self.require_mode(OperatingMode.PAPER, OperatingMode.LIVE)

    def history(self) -> Sequence[ModeEvent]:
        return tuple(
            _event_from_row(row)
            for row in self._store.mode_event_rows(self._state_key)
        )
