"""SQLite journal, decision-trace and audit store (Phase 9, P0-6; spec §10).

SQLite is the source of truth. Every journal entry and decision row carries the
data reference, strategy/config version hash, risk verdict and decision that
produced it, so a trade can be reconstructed from local records alone. Audit
rows are append-only and hash-chained (tamper-evident).

No Notion or network code lives here.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional

from aeigis.contracts.timestamps import ensure_utc
from aeigis.journal.models import (
    AuditEntry,
    AuditRecord,
    JournalDecision,
    JournalEntry,
)
from aeigis.risk.hashing import stable_hash

GENESIS_HASH = "GENESIS"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS journal_entries (
    entry_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    proposal_id TEXT,
    trade_id TEXT,
    instrument TEXT NOT NULL,
    market_type TEXT NOT NULL,
    mode TEXT NOT NULL,
    classification TEXT NOT NULL,
    h4_bias TEXT,
    m15_bos_json TEXT,
    ob_high TEXT,
    ob_low TEXT,
    ob_status TEXT,
    m5_confirmation TEXT,
    entry_price TEXT,
    stop_loss TEXT,
    take_profit TEXT,
    volume TEXT,
    risk_pct TEXT,
    rr TEXT,
    costs_json TEXT NOT NULL,
    outcome TEXT,
    r_multiple REAL,
    screenshots_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    risk_verdict_json TEXT NOT NULL,
    risk_input_hash TEXT,
    risk_config_hash TEXT,
    strategy_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    data_reference TEXT NOT NULL,
    decision TEXT NOT NULL,
    notion_synced_at TEXT
);

CREATE TABLE IF NOT EXISTS decision_audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    decision_id TEXT NOT NULL UNIQUE,
    occurred_at TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    trade_id TEXT,
    entry_id TEXT,
    decision TEXT NOT NULL,
    data_reference TEXT NOT NULL,
    strategy_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    risk_verdict_json TEXT NOT NULL,
    risk_input_hash TEXT,
    risk_config_hash TEXT,
    actor TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    entity TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    record_hash TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_decision_audit_no_update
BEFORE UPDATE ON decision_audit
BEGIN
    SELECT RAISE(ABORT, 'decision_audit is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_decision_audit_no_delete
BEFORE DELETE ON decision_audit
BEGIN
    SELECT RAISE(ABORT, 'decision_audit is append-only');
END;

CREATE INDEX IF NOT EXISTS idx_journal_created ON journal_entries (created_at);
CREATE INDEX IF NOT EXISTS idx_journal_proposal ON journal_entries (proposal_id);
CREATE INDEX IF NOT EXISTS idx_decision_proposal ON decision_audit (proposal_id);
"""


class JournalError(RuntimeError):
    """Base class for journal persistence failures."""


class AuditTamperedError(JournalError):
    """The append-only audit hash chain does not verify."""


def _dt(value: datetime) -> str:
    return ensure_utc(value).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


def _dec(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value)


def _audit_hash(row: dict[str, Any]) -> str:
    return stable_hash(
        {
            "ts": row["ts"],
            "actor": row["actor"],
            "action": row["action"],
            "entity": row["entity"],
            "entity_id": row["entity_id"],
            "payload": row["payload_json"],
            "prev_hash": row["prev_hash"],
        }
    )


class JournalStore:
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

    def __enter__(self) -> "JournalStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------- journal
    def insert_entry(self, entry: JournalEntry) -> bool:
        cursor = self._conn.execute(
            """
            INSERT OR IGNORE INTO journal_entries (
                entry_id, created_at, proposal_id, trade_id, instrument,
                market_type, mode, classification, h4_bias, m15_bos_json,
                ob_high, ob_low, ob_status, m5_confirmation, entry_price,
                stop_loss, take_profit, volume, risk_pct, rr, costs_json,
                outcome, r_multiple, screenshots_json, reason,
                risk_verdict_json, risk_input_hash, risk_config_hash,
                strategy_version, config_hash, data_reference, decision,
                notion_synced_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                entry.entry_id,
                _dt(entry.created_at),
                entry.proposal_id,
                entry.trade_id,
                entry.instrument,
                entry.market_type,
                entry.mode,
                entry.classification,
                entry.h4_bias,
                _json(entry.m15_bos) if entry.m15_bos is not None else None,
                _dec(entry.ob_high),
                _dec(entry.ob_low),
                entry.ob_status,
                entry.m5_confirmation,
                _dec(entry.entry_price),
                _dec(entry.stop_loss),
                _dec(entry.take_profit),
                _dec(entry.volume),
                _dec(entry.risk_pct),
                _dec(entry.rr),
                _json(entry.costs),
                entry.outcome,
                entry.r_multiple,
                _json(list(entry.screenshots)),
                entry.reason,
                _json(entry.risk_verdict),
                entry.risk_input_hash,
                entry.risk_config_hash,
                entry.strategy_version,
                entry.config_hash,
                entry.data_reference,
                entry.decision,
                _dt(entry.notion_synced_at) if entry.notion_synced_at else None,
            ),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def get_entry(self, entry_id: str) -> Optional[JournalEntry]:
        row = self._conn.execute(
            "SELECT * FROM journal_entries WHERE entry_id = ?", (entry_id,)
        ).fetchone()
        return None if row is None else self._entry_from_row(row)

    def _entry_from_row(self, row: sqlite3.Row) -> JournalEntry:
        return JournalEntry(
            entry_id=row["entry_id"],
            created_at=row["created_at"],
            proposal_id=row["proposal_id"],
            trade_id=row["trade_id"],
            instrument=row["instrument"],
            market_type=row["market_type"],
            mode=row["mode"],
            classification=row["classification"],
            h4_bias=row["h4_bias"],
            m15_bos=(
                json.loads(row["m15_bos_json"])
                if row["m15_bos_json"] is not None
                else None
            ),
            ob_high=row["ob_high"],
            ob_low=row["ob_low"],
            ob_status=row["ob_status"],
            m5_confirmation=row["m5_confirmation"],
            entry_price=row["entry_price"],
            stop_loss=row["stop_loss"],
            take_profit=row["take_profit"],
            volume=row["volume"],
            risk_pct=row["risk_pct"],
            rr=row["rr"],
            costs=json.loads(row["costs_json"]),
            outcome=row["outcome"],
            r_multiple=row["r_multiple"],
            screenshots=tuple(json.loads(row["screenshots_json"])),
            reason=row["reason"],
            risk_verdict=json.loads(row["risk_verdict_json"]),
            risk_input_hash=row["risk_input_hash"],
            risk_config_hash=row["risk_config_hash"],
            strategy_version=row["strategy_version"],
            config_hash=row["config_hash"],
            data_reference=row["data_reference"],
            decision=row["decision"],
            notion_synced_at=row["notion_synced_at"],
        )

    def mark_notion_synced(self, entry_id: str, synced_at: datetime) -> bool:
        cursor = self._conn.execute(
            "UPDATE journal_entries SET notion_synced_at = ? WHERE entry_id = ?",
            (_dt(synced_at), entry_id),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    # ------------------------------------------------------------ decisions
    def insert_decision(self, decision: JournalDecision) -> bool:
        cursor = self._conn.execute(
            """
            INSERT OR IGNORE INTO decision_audit (
                decision_id, occurred_at, proposal_id, trade_id, entry_id,
                decision, data_reference, strategy_version, config_hash,
                risk_verdict_json, risk_input_hash, risk_config_hash, actor,
                payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                decision.decision_id,
                _dt(decision.occurred_at),
                decision.proposal_id,
                decision.trade_id,
                decision.entry_id,
                decision.decision,
                decision.data_reference,
                decision.strategy_version,
                decision.config_hash,
                _json(decision.risk_verdict),
                decision.risk_input_hash,
                decision.risk_config_hash,
                decision.actor,
                _json(decision.payload),
            ),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def get_decision(self, decision_id: str) -> Optional[JournalDecision]:
        row = self._conn.execute(
            "SELECT * FROM decision_audit WHERE decision_id = ?", (decision_id,)
        ).fetchone()
        return None if row is None else self._decision_from_row(row)

    def trace_proposal(self, proposal_id: str) -> list[JournalDecision]:
        rows = self._conn.execute(
            """
            SELECT * FROM decision_audit
            WHERE proposal_id = ? ORDER BY id
            """,
            (proposal_id,),
        ).fetchall()
        return [self._decision_from_row(row) for row in rows]

    def _decision_from_row(self, row: sqlite3.Row) -> JournalDecision:
        return JournalDecision(
            decision_id=row["decision_id"],
            occurred_at=row["occurred_at"],
            proposal_id=row["proposal_id"],
            trade_id=row["trade_id"],
            entry_id=row["entry_id"],
            decision=row["decision"],
            data_reference=row["data_reference"],
            strategy_version=row["strategy_version"],
            config_hash=row["config_hash"],
            risk_verdict=json.loads(row["risk_verdict_json"]),
            risk_input_hash=row["risk_input_hash"],
            risk_config_hash=row["risk_config_hash"],
            actor=row["actor"],
            payload=json.loads(row["payload_json"]),
        )

    # ---------------------------------------------------------------- audit
    def append_audit(self, record: AuditRecord) -> AuditEntry:
        last = self._conn.execute(
            "SELECT record_hash FROM audit_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        prev_hash = last["record_hash"] if last is not None else GENESIS_HASH
        row = {
            "ts": _dt(record.ts),
            "actor": record.actor,
            "action": record.action,
            "entity": record.entity,
            "entity_id": record.entity_id,
            "payload_json": _json(record.payload),
            "prev_hash": prev_hash,
        }
        row["record_hash"] = _audit_hash(row)
        cursor = self._conn.execute(
            """
            INSERT INTO audit_log (
                ts, actor, action, entity, entity_id, payload_json,
                prev_hash, record_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["ts"],
                row["actor"],
                row["action"],
                row["entity"],
                row["entity_id"],
                row["payload_json"],
                row["prev_hash"],
                row["record_hash"],
            ),
        )
        self._conn.commit()
        return AuditEntry(
            audit_id=int(cursor.lastrowid or 0),
            ts=record.ts,
            actor=record.actor,
            action=record.action,
            entity=record.entity,
            entity_id=record.entity_id,
            payload=record.payload,
            prev_hash=prev_hash,
            record_hash=row["record_hash"],
        )

    def audit_entries(self) -> list[AuditEntry]:
        rows = self._conn.execute("SELECT * FROM audit_log ORDER BY id").fetchall()
        entries: list[AuditEntry] = []
        for row in rows:
            entries.append(
                AuditEntry(
                    audit_id=int(row["id"]),
                    ts=row["ts"],
                    actor=row["actor"],
                    action=row["action"],
                    entity=row["entity"],
                    entity_id=row["entity_id"],
                    payload=json.loads(row["payload_json"]),
                    prev_hash=row["prev_hash"],
                    record_hash=row["record_hash"],
                )
            )
        return entries

    def verify_audit_chain(self) -> bool:
        prev = GENESIS_HASH
        for entry in self.audit_entries():
            if entry.prev_hash != prev:
                return False
            row = {
                "ts": _dt(entry.ts),
                "actor": entry.actor,
                "action": entry.action,
                "entity": entry.entity,
                "entity_id": entry.entity_id,
                "payload_json": _json(entry.payload),
                "prev_hash": entry.prev_hash,
            }
            if _audit_hash(row) != entry.record_hash:
                return False
            prev = entry.record_hash
        return True

    # --------------------------------------------------------------- counts
    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for label, table in (
            ("journal_entries", "journal_entries"),
            ("decisions", "decision_audit"),
            ("audit", "audit_log"),
        ):
            row = self._conn.execute(
                f"SELECT COUNT(*) AS n FROM {table}"
            ).fetchone()
            result[label] = int(row["n"])
        return result
