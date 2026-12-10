"""SQLite persistence for per-trade approvals (Phase 9, P0-2).

The current approval row carries an integrity checksum, and the transition log
is append-only. Journal audit rows (hash-chained) are written by the service.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from aeigis.approval.models import (
    ApprovalAction,
    ApprovalAlreadyDecided,
    ApprovalEvent,
    ApprovalNotFound,
    ApprovalRecord,
    ApprovalStatus,
    ApprovalTamperedError,
    ProposalConflict,
)
from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.timestamps import ensure_utc
from aeigis.modes.models import OperatingMode
from aeigis.risk.hashing import stable_hash

_HASH_FIELDS = (
    "status",
    "mode",
    "symbol",
    "venue",
    "side",
    "entry_price",
    "stop_loss",
    "take_profit",
    "volume",
    "monetary_risk",
    "rr",
    "risk_approved",
    "risk_input_hash",
    "risk_config_hash",
    "created_at",
    "updated_at",
    "submitted_by",
    "decided_by",
    "decided_at",
    "decision_reason",
    "human_authorized",
    "data_reference",
    "strategy_version",
    "config_hash",
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trade_approvals (
    proposal_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    mode TEXT NOT NULL,
    symbol TEXT NOT NULL,
    venue TEXT NOT NULL,
    side TEXT NOT NULL,
    entry_price TEXT NOT NULL,
    stop_loss TEXT,
    take_profit TEXT,
    volume TEXT,
    monetary_risk TEXT,
    rr TEXT,
    risk_approved INTEGER NOT NULL,
    risk_input_hash TEXT NOT NULL,
    risk_config_hash TEXT NOT NULL,
    risk_verdict_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    submitted_by TEXT NOT NULL,
    decided_by TEXT,
    decided_at TEXT,
    decision_reason TEXT,
    human_authorized INTEGER NOT NULL DEFAULT 0,
    data_reference TEXT NOT NULL DEFAULT '',
    strategy_version TEXT NOT NULL DEFAULT '',
    config_hash TEXT NOT NULL DEFAULT '',
    state_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS approval_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    proposal_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    action TEXT NOT NULL,
    previous_status TEXT,
    new_status TEXT NOT NULL,
    actor TEXT NOT NULL,
    human_authorized INTEGER NOT NULL DEFAULT 0,
    reason TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TRIGGER IF NOT EXISTS trg_approval_events_no_update
BEFORE UPDATE ON approval_events
BEGIN
    SELECT RAISE(ABORT, 'approval_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_approval_events_no_delete
BEFORE DELETE ON approval_events
BEGIN
    SELECT RAISE(ABORT, 'approval_events is append-only');
END;

CREATE INDEX IF NOT EXISTS idx_approval_status ON trade_approvals (status);
CREATE INDEX IF NOT EXISTS idx_approval_events_proposal
    ON approval_events (proposal_id, id);
"""


def _dt(value: datetime) -> str:
    return ensure_utc(value).isoformat()


def _dec(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


def _state_hash(row: dict[str, Any]) -> str:
    payload = {"proposal_id": row["proposal_id"]}
    for field in _HASH_FIELDS:
        payload[field] = row[field]
    return stable_hash(payload)


def _record_from_row(row: sqlite3.Row) -> ApprovalRecord:
    values = dict(row)
    expected = values.get("state_hash")
    if expected is not None and _state_hash(values) != expected:
        raise ApprovalTamperedError(
            f"trade_approvals row {values['proposal_id']!r} failed its checksum"
        )
    return ApprovalRecord(
        proposal_id=row["proposal_id"],
        status=ApprovalStatus(row["status"]),
        mode=OperatingMode(row["mode"]),
        symbol=row["symbol"],
        venue=Venue(row["venue"]),
        side=Side(row["side"]),
        entry_price=Decimal(row["entry_price"]),
        stop_loss=(Decimal(row["stop_loss"]) if row["stop_loss"] else None),
        take_profit=(Decimal(row["take_profit"]) if row["take_profit"] else None),
        volume=(Decimal(row["volume"]) if row["volume"] is not None else None),
        monetary_risk=(
            Decimal(row["monetary_risk"]) if row["monetary_risk"] is not None else None
        ),
        rr=(Decimal(row["rr"]) if row["rr"] is not None else None),
        risk_approved=bool(row["risk_approved"]),
        risk_input_hash=row["risk_input_hash"],
        risk_config_hash=row["risk_config_hash"],
        risk_verdict=json.loads(row["risk_verdict_json"]),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        submitted_by=row["submitted_by"],
        decided_by=row["decided_by"],
        decided_at=row["decided_at"],
        decision_reason=row["decision_reason"],
        human_authorized=bool(row["human_authorized"]),
        data_reference=row["data_reference"],
        strategy_version=row["strategy_version"],
        config_hash=row["config_hash"],
    )


def _event_from_row(row: sqlite3.Row) -> ApprovalEvent:
    return ApprovalEvent(
        event_id=int(row["id"]),
        proposal_id=row["proposal_id"],
        occurred_at=row["occurred_at"],
        action=ApprovalAction(row["action"]),
        previous_status=(
            ApprovalStatus(row["previous_status"])
            if row["previous_status"] is not None
            else None
        ),
        new_status=ApprovalStatus(row["new_status"]),
        actor=row["actor"],
        human_authorized=bool(row["human_authorized"]),
        reason=row["reason"],
        payload=json.loads(row["payload_json"]),
    )


class ApprovalStore:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        if db_path != ":memory:":
            Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "ApprovalStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _row(self, proposal_id: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM trade_approvals WHERE proposal_id = ?", (proposal_id,)
        ).fetchone()

    def get(self, proposal_id: str) -> Optional[ApprovalRecord]:
        row = self._row(proposal_id)
        return None if row is None else _record_from_row(row)

    def require(self, proposal_id: str) -> ApprovalRecord:
        record = self.get(proposal_id)
        if record is None:
            raise ApprovalNotFound(f"proposal {proposal_id!r} not found")
        return record

    def insert(self, record: ApprovalRecord) -> tuple[ApprovalRecord, bool]:
        existing = self.get(record.proposal_id)
        if existing is not None:
            if existing.risk_input_hash != record.risk_input_hash:
                raise ProposalConflict(
                    f"proposal {record.proposal_id!r} already registered with "
                    "different risk inputs"
                )
            return existing, False
        values = {
            "proposal_id": record.proposal_id,
            "status": record.status.value,
            "mode": record.mode.value,
            "symbol": record.symbol,
            "venue": record.venue.value,
            "side": record.side.value,
            "entry_price": str(record.entry_price),
            "stop_loss": _dec(record.stop_loss),
            "take_profit": _dec(record.take_profit),
            "volume": _dec(record.volume),
            "monetary_risk": _dec(record.monetary_risk),
            "rr": _dec(record.rr),
            "risk_approved": 1 if record.risk_approved else 0,
            "risk_input_hash": record.risk_input_hash,
            "risk_config_hash": record.risk_config_hash,
            "risk_verdict_json": _json(record.risk_verdict),
            "created_at": _dt(record.created_at),
            "updated_at": _dt(record.updated_at),
            "submitted_by": record.submitted_by,
            "decided_by": record.decided_by,
            "decided_at": _dt(record.decided_at) if record.decided_at else None,
            "decision_reason": record.decision_reason,
            "human_authorized": 1 if record.human_authorized else 0,
            "data_reference": record.data_reference,
            "strategy_version": record.strategy_version,
            "config_hash": record.config_hash,
        }
        values["state_hash"] = _state_hash(values)
        self._conn.execute(
            """
            INSERT INTO trade_approvals (
                proposal_id, status, mode, symbol, venue, side, entry_price,
                stop_loss, take_profit, volume, monetary_risk, rr,
                risk_approved, risk_input_hash, risk_config_hash,
                risk_verdict_json, created_at, updated_at, submitted_by,
                decided_by, decided_at, decision_reason, human_authorized,
                data_reference, strategy_version, config_hash, state_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                values["proposal_id"],
                values["status"],
                values["mode"],
                values["symbol"],
                values["venue"],
                values["side"],
                values["entry_price"],
                values["stop_loss"],
                values["take_profit"],
                values["volume"],
                values["monetary_risk"],
                values["rr"],
                values["risk_approved"],
                values["risk_input_hash"],
                values["risk_config_hash"],
                values["risk_verdict_json"],
                values["created_at"],
                values["updated_at"],
                values["submitted_by"],
                values["decided_by"],
                values["decided_at"],
                values["decision_reason"],
                values["human_authorized"],
                values["data_reference"],
                values["strategy_version"],
                values["config_hash"],
                values["state_hash"],
            ),
        )
        self._conn.commit()
        return self.require(record.proposal_id), True

    def transition(
        self,
        proposal_id: str,
        *,
        expected_status: ApprovalStatus,
        new_status: ApprovalStatus,
        occurred_at: datetime,
        decided_by: str,
        decision_reason: str,
        human_authorized: bool,
    ) -> ApprovalRecord:
        row = self._row(proposal_id)
        if row is None:
            raise ApprovalNotFound(f"proposal {proposal_id!r} not found")
        if row["status"] != expected_status.value:
            raise ApprovalAlreadyDecided(
                f"proposal {proposal_id!r} is {row['status']}, "
                f"expected {expected_status.value}"
            )
        values = dict(row)
        values.update(
            {
                "status": new_status.value,
                "updated_at": _dt(occurred_at),
                "decided_by": decided_by,
                "decided_at": _dt(occurred_at),
                "decision_reason": decision_reason,
                "human_authorized": 1 if human_authorized else 0,
            }
        )
        values["state_hash"] = _state_hash(values)
        cursor = self._conn.execute(
            """
            UPDATE trade_approvals SET
                status = ?, updated_at = ?, decided_by = ?, decided_at = ?,
                decision_reason = ?, human_authorized = ?, state_hash = ?
            WHERE proposal_id = ? AND status = ?
            """,
            (
                values["status"],
                values["updated_at"],
                values["decided_by"],
                values["decided_at"],
                values["decision_reason"],
                values["human_authorized"],
                values["state_hash"],
                proposal_id,
                expected_status.value,
            ),
        )
        if cursor.rowcount == 0:
            raise ApprovalAlreadyDecided(
                f"proposal {proposal_id!r} changed concurrently"
            )
        self._conn.commit()
        return self.require(proposal_id)

    def append_event(self, event: ApprovalEvent) -> ApprovalEvent:
        cursor = self._conn.execute(
            """
            INSERT INTO approval_events (
                proposal_id, occurred_at, action, previous_status, new_status,
                actor, human_authorized, reason, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                event.proposal_id,
                _dt(event.occurred_at),
                event.action.value,
                event.previous_status.value if event.previous_status else None,
                event.new_status.value,
                event.actor,
                1 if event.human_authorized else 0,
                event.reason,
                _json(event.payload),
            ),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT * FROM approval_events WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        assert row is not None
        return _event_from_row(row)

    def events(self, proposal_id: Optional[str] = None) -> list[ApprovalEvent]:
        if proposal_id is None:
            rows = self._conn.execute(
                "SELECT * FROM approval_events ORDER BY id"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM approval_events WHERE proposal_id = ? ORDER BY id",
                (proposal_id,),
            ).fetchall()
        return [_event_from_row(row) for row in rows]

    def list_by_status(self, status: ApprovalStatus) -> list[ApprovalRecord]:
        rows = self._conn.execute(
            "SELECT * FROM trade_approvals WHERE status = ? ORDER BY created_at, proposal_id",
            (status.value,),
        ).fetchall()
        return [_record_from_row(row) for row in rows]

    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for label, table in (
            ("approvals", "trade_approvals"),
            ("approval_events", "approval_events"),
        ):
            row = self._conn.execute(
                f"SELECT COUNT(*) AS n FROM {table}"
            ).fetchone()
            result[label] = int(row["n"])
        return result
