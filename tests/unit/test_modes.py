"""Operating modes and human-authorized LIVE escalation (P0-2, spec §8)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pytest

from aeigis.journal import JournalStore
from aeigis.modes import (
    LiveAuthorizationRequired,
    LiveModeDisabled,
    ModeConfig,
    ModeManager,
    OperatingMode,
)
from aeigis.riskstate import RiskStateStore
from tests.unit.risk_fixtures import NOW


class TestOperatingModes:
    def test_live_is_off_by_default(self) -> None:
        with RiskStateStore(":memory:") as risk_state:
            manager = ModeManager(risk_state)
            assert manager.current_mode() is OperatingMode.RESEARCH
            status = manager.status()
            assert status.mode is OperatingMode.RESEARCH
            assert status.live_enabled_by_config is False
            assert status.live_authorized is False
            with pytest.raises(LiveModeDisabled):
                manager.enter_live(
                    actor="human-operator",
                    reason="try live",
                    occurred_at=NOW,
                    human_authorized=True,
                )
            assert manager.current_mode() is OperatingMode.RESEARCH
            assert risk_state.mode_event_rows() == []

    def test_live_requires_human_authorization_even_when_configured(self) -> None:
        with RiskStateStore(":memory:") as risk_state:
            manager = ModeManager(
                risk_state, config=ModeConfig(live_enabled=True)
            )
            with pytest.raises(LiveAuthorizationRequired):
                manager.enter_live(
                    actor="human-operator",
                    reason="no auth flag",
                    occurred_at=NOW,
                    human_authorized=False,
                )
            with pytest.raises(LiveAuthorizationRequired):
                manager.enter_live(
                    actor="system",
                    reason="automated escalation",
                    occurred_at=NOW,
                    human_authorized=True,
                )
            assert manager.current_mode() is OperatingMode.RESEARCH
            assert risk_state.mode_event_rows() == []

    def test_live_authorization_is_persisted_and_hash_chain_audited(self) -> None:
        db = ":memory:"
        with RiskStateStore(db) as risk_state, JournalStore(":memory:") as journal:
            manager = ModeManager(
                risk_state,
                config=ModeConfig(live_enabled=True),
                journal=journal,
            )
            status = manager.enter_live(
                actor="human-operator",
                reason="go-live sign-off",
                occurred_at=NOW,
                human_authorized=True,
            )
            assert status.mode is OperatingMode.LIVE
            assert status.live_authorized is True
            assert status.live_authorization is not None
            assert status.live_authorization.human_authorized is True

            rows = risk_state.mode_event_rows()
            assert len(rows) == 1
            assert rows[0]["from_mode"] == "RESEARCH"
            assert rows[0]["to_mode"] == "LIVE"
            assert rows[0]["human_authorized"] is True

            actions = [entry.action for entry in journal.audit_entries()]
            assert actions == ["LIVE_MODE_AUTHORIZED"]
            assert journal.verify_audit_chain() is True

            # A fresh manager sees the persisted LIVE state.
            restarted = ModeManager(
                risk_state,
                config=ModeConfig(live_enabled=True),
                journal=journal,
            )
            assert restarted.current_mode() is OperatingMode.LIVE

    def test_downgrade_is_allowed_and_re_escalation_requires_new_auth(self) -> None:
        with RiskStateStore(":memory:") as risk_state:
            manager = ModeManager(
                risk_state, config=ModeConfig(live_enabled=True)
            )
            manager.enter_live(
                actor="human-operator",
                reason="initial",
                occurred_at=NOW,
                human_authorized=True,
            )
            paper = manager.enter_paper(
                actor="human-operator", reason="rollback", occurred_at=NOW
            )
            assert paper.mode is OperatingMode.PAPER
            assert paper.live_authorized is False

            with pytest.raises(LiveAuthorizationRequired):
                manager.enter_live(
                    actor="human-operator",
                    reason="retry without auth",
                    occurred_at=NOW,
                )
            assert manager.current_mode() is OperatingMode.PAPER

            manager.enter_live(
                actor="human-operator",
                reason="re-authorize",
                occurred_at=NOW,
                human_authorized=True,
            )
            assert manager.current_mode() is OperatingMode.LIVE
            assert len(manager.history()) == 3

    def test_mode_event_log_is_append_only(self) -> None:
        with RiskStateStore(":memory:") as risk_state:
            manager = ModeManager(
                risk_state, config=ModeConfig(live_enabled=True)
            )
            manager.enter_live(
                actor="human-operator",
                reason="live",
                occurred_at=NOW,
                human_authorized=True,
            )
            with pytest.raises(sqlite3.DatabaseError):
                risk_state._conn.execute(
                    "UPDATE mode_events SET actor = 'attacker'"
                )
            with pytest.raises(sqlite3.DatabaseError):
                risk_state._conn.execute("DELETE FROM mode_events")

    def test_require_mode_helpers(self) -> None:
        from aeigis.modes import ModeTransitionDenied

        with RiskStateStore(":memory:") as risk_state:
            manager = ModeManager(risk_state)
            assert manager.require_mode(OperatingMode.RESEARCH) is (
                OperatingMode.RESEARCH
            )
            with pytest.raises(ModeTransitionDenied):
                manager.require_live()
            manager.enter_paper(
                actor="human", reason="paper", occurred_at=NOW
            )
            assert manager.require_paper_or_live() is OperatingMode.PAPER


def test_mode_uses_utc_aware_timestamps() -> None:
    with RiskStateStore(":memory:") as risk_state:
        manager = ModeManager(
            risk_state, config=ModeConfig(live_enabled=True)
        )
        status = manager.enter_live(
            actor="human",
            reason="ok",
            occurred_at=datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc),
            human_authorized=True,
        )
        assert status.last_event is not None
        assert status.last_event.occurred_at == NOW
