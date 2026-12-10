"""SQLite order ledger, fills, events and reconciliation history (P0-3).

``client_order_id`` is the primary key and idempotency key. The mutable order
row carries an integrity checksum; fills, order events and reconciliation rows
are append-only.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Optional

from aeigis.contracts.enums import OrderType, Side, Venue
from aeigis.contracts.timestamps import ensure_utc
from aeigis.execution.errors import (
    DuplicateClientOrderId,
    InvalidOrderTransition,
    OrderNotFound,
    OrderStateTamperedError,
)
from aeigis.execution.models import (
    OPEN_ORDER_STATES,
    Fill,
    OrderRecord,
    OrderState,
    OrderStatusSnapshot,
    ReconciliationResult,
    ReconciliationStatus,
)
from aeigis.risk.hashing import stable_hash

_HASH_FIELDS = (
    "proposal_id",
    "venue_order_id",
    "symbol",
    "venue",
    "side",
    "order_type",
    "requested_volume",
    "filled_volume",
    "avg_fill_price",
    "price",
    "stop_loss",
    "take_profit",
    "state",
    "submitted_at",
    "updated_at",
    "broker_status_raw",
    "last_error",
    "risk_input_hash",
    "risk_config_hash",
    "strategy_version",
    "config_hash",
)

_ALLOWED_TRANSITIONS: dict[OrderState, frozenset[OrderState]] = {
    OrderState.NEW: frozenset(
        {
            OrderState.SUBMITTED,
            OrderState.PARTIAL,
            OrderState.FILLED,
            OrderState.REJECTED,
            OrderState.CANCELED,
        }
    ),
    OrderState.SUBMITTED: frozenset(
        {
            OrderState.SUBMITTED,
            OrderState.PARTIAL,
            OrderState.FILLED,
            OrderState.REJECTED,
            OrderState.CANCELED,
        }
    ),
    OrderState.PARTIAL: frozenset(
        {
            OrderState.PARTIAL,
            OrderState.FILLED,
            OrderState.REJECTED,
            OrderState.CANCELED,
        }
    ),
    OrderState.FILLED: frozenset(),
    OrderState.REJECTED: frozenset(),
    OrderState.CANCELED: frozenset(),
}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    client_order_id TEXT PRIMARY KEY,
    proposal_id TEXT NOT NULL,
    venue_order_id TEXT,
    symbol TEXT NOT NULL,
    venue TEXT NOT NULL,
    side TEXT NOT NULL,
    order_type TEXT NOT NULL,
    requested_volume TEXT NOT NULL,
    filled_volume TEXT NOT NULL,
    avg_fill_price TEXT,
    price TEXT,
    stop_loss TEXT,
    take_profit TEXT,
    state TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    broker_status_raw TEXT NOT NULL DEFAULT '',
    last_error TEXT,
    risk_input_hash TEXT,
    risk_config_hash TEXT,
    strategy_version TEXT NOT NULL DEFAULT '',
    config_hash TEXT NOT NULL DEFAULT '',
    state_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS order_fills (
    client_order_id TEXT NOT NULL,
    fill_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    price TEXT NOT NULL,
    volume TEXT NOT NULL,
    commission TEXT NOT NULL DEFAULT '0',
    PRIMARY KEY (client_order_id, fill_id)
);

CREATE TABLE IF NOT EXISTS order_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    client_order_id TEXT NOT NULL,
    action TEXT NOT NULL,
    previous_state TEXT,
    new_state TEXT NOT NULL,
    actor TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS reconciliations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    status TEXT NOT NULL,
    source TEXT NOT NULL,
    result_json TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS trg_order_fills_no_update
BEFORE UPDATE ON order_fills
BEGIN
    SELECT RAISE(ABORT, 'order_fills is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_order_fills_no_delete
BEFORE DELETE ON order_fills
BEGIN
    SELECT RAISE(ABORT, 'order_fills is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_order_events_no_update
BEFORE UPDATE ON order_events
BEGIN
    SELECT RAISE(ABORT, 'order_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_order_events_no_delete
BEFORE DELETE ON order_events
BEGIN
    SELECT RAISE(ABORT, 'order_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_reconciliations_no_update
BEFORE UPDATE ON reconciliations
BEGIN
    SELECT RAISE(ABORT, 'reconciliations is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_reconciliations_no_delete
BEFORE DELETE ON reconciliations
BEGIN
    SELECT RAISE(ABORT, 'reconciliations is append-only');
END;

CREATE INDEX IF NOT EXISTS idx_orders_state ON orders (state);
CREATE INDEX IF NOT EXISTS idx_order_events_client ON order_events (client_order_id, id);
"""


def _dt(value: datetime) -> str:
    return ensure_utc(value).isoformat()


def _dec(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value)


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


def _order_hash(values: dict[str, Any]) -> str:
    payload = {"client_order_id": values["client_order_id"]}
    for field in _HASH_FIELDS:
        payload[field] = values[field]
    return stable_hash(payload)


def _record_from_row(row: sqlite3.Row) -> OrderRecord:
    values = dict(row)
    expected = values.get("state_hash")
    if expected is not None and _order_hash(values) != expected:
        raise OrderStateTamperedError(
            f"order {values['client_order_id']!r} failed its checksum"
        )
    return OrderRecord(
        client_order_id=row["client_order_id"],
        proposal_id=row["proposal_id"],
        venue_order_id=row["venue_order_id"],
        symbol=row["symbol"],
        venue=Venue(row["venue"]),
        side=Side(row["side"]),
        order_type=OrderType(row["order_type"]),
        requested_volume=Decimal(row["requested_volume"]),
        filled_volume=Decimal(row["filled_volume"]),
        avg_fill_price=(
            Decimal(row["avg_fill_price"]) if row["avg_fill_price"] is not None else None
        ),
        price=(Decimal(row["price"]) if row["price"] is not None else None),
        stop_loss=(Decimal(row["stop_loss"]) if row["stop_loss"] is not None else None),
        take_profit=(
            Decimal(row["take_profit"]) if row["take_profit"] is not None else None
        ),
        state=OrderState(row["state"]),
        submitted_at=row["submitted_at"],
        updated_at=row["updated_at"],
        broker_status_raw=row["broker_status_raw"],
        last_error=row["last_error"],
        risk_input_hash=row["risk_input_hash"],
        risk_config_hash=row["risk_config_hash"],
        strategy_version=row["strategy_version"],
        config_hash=row["config_hash"],
    )


class OrderStore:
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

    def __enter__(self) -> "OrderStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _row(self, client_order_id: str) -> Optional[sqlite3.Row]:
        return self._conn.execute(
            "SELECT * FROM orders WHERE client_order_id = ?", (client_order_id,)
        ).fetchone()

    def get(self, client_order_id: str) -> Optional[OrderRecord]:
        row = self._row(client_order_id)
        return None if row is None else _record_from_row(row)

    def require(self, client_order_id: str) -> OrderRecord:
        record = self.get(client_order_id)
        if record is None:
            raise OrderNotFound(f"order {client_order_id!r} not found")
        return record

    def all_orders(self) -> list[OrderRecord]:
        rows = self._conn.execute(
            "SELECT * FROM orders ORDER BY submitted_at, client_order_id"
        ).fetchall()
        return [_record_from_row(row) for row in rows]

    def open_orders(self) -> list[OrderRecord]:
        placeholders = ", ".join("?" for _ in OPEN_ORDER_STATES)
        rows = self._conn.execute(
            f"SELECT * FROM orders WHERE state IN ({placeholders}) "
            "ORDER BY submitted_at, client_order_id",
            tuple(state.value for state in OPEN_ORDER_STATES),
        ).fetchall()
        return [_record_from_row(row) for row in rows]

    def insert(self, record: OrderRecord) -> bool:
        existing = self._row(record.client_order_id)
        if existing is not None:
            current = _record_from_row(existing)
            if (
                current.proposal_id != record.proposal_id
                or current.symbol != record.symbol
                or current.side is not record.side
                or current.requested_volume != record.requested_volume
                or current.price != record.price
            ):
                raise DuplicateClientOrderId(
                    f"client_order_id {record.client_order_id!r} was reused for a "
                    "different order intent"
                )
            return False
        values = {
            "client_order_id": record.client_order_id,
            "proposal_id": record.proposal_id,
            "venue_order_id": record.venue_order_id,
            "symbol": record.symbol,
            "venue": record.venue.value,
            "side": record.side.value,
            "order_type": record.order_type.value,
            "requested_volume": str(record.requested_volume),
            "filled_volume": str(record.filled_volume),
            "avg_fill_price": _dec(record.avg_fill_price),
            "price": _dec(record.price),
            "stop_loss": _dec(record.stop_loss),
            "take_profit": _dec(record.take_profit),
            "state": record.state.value,
            "submitted_at": _dt(record.submitted_at),
            "updated_at": _dt(record.updated_at),
            "broker_status_raw": record.broker_status_raw,
            "last_error": record.last_error,
            "risk_input_hash": record.risk_input_hash,
            "risk_config_hash": record.risk_config_hash,
            "strategy_version": record.strategy_version,
            "config_hash": record.config_hash,
        }
        values["state_hash"] = _order_hash(values)
        self._conn.execute(
            """
            INSERT INTO orders (
                client_order_id, proposal_id, venue_order_id, symbol, venue,
                side, order_type, requested_volume, filled_volume, avg_fill_price,
                price, stop_loss, take_profit, state, submitted_at, updated_at,
                broker_status_raw, last_error, risk_input_hash, risk_config_hash,
                strategy_version, config_hash, state_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      ?, ?, ?, ?)
            """,
            (
                values["client_order_id"],
                values["proposal_id"],
                values["venue_order_id"],
                values["symbol"],
                values["venue"],
                values["side"],
                values["order_type"],
                values["requested_volume"],
                values["filled_volume"],
                values["avg_fill_price"],
                values["price"],
                values["stop_loss"],
                values["take_profit"],
                values["state"],
                values["submitted_at"],
                values["updated_at"],
                values["broker_status_raw"],
                values["last_error"],
                values["risk_input_hash"],
                values["risk_config_hash"],
                values["strategy_version"],
                values["config_hash"],
                values["state_hash"],
            ),
        )
        self._conn.commit()
        return True

    def _write(self, values: dict[str, Any]) -> OrderRecord:
        values["state_hash"] = _order_hash(values)
        self._conn.execute(
            """
            UPDATE orders SET
                venue_order_id = ?, filled_volume = ?, avg_fill_price = ?,
                state = ?, updated_at = ?, broker_status_raw = ?,
                last_error = ?, state_hash = ?
            WHERE client_order_id = ?
            """,
            (
                values["venue_order_id"],
                values["filled_volume"],
                values["avg_fill_price"],
                values["state"],
                values["updated_at"],
                values["broker_status_raw"],
                values["last_error"],
                values["state_hash"],
                values["client_order_id"],
            ),
        )
        self._conn.commit()
        return self.require(values["client_order_id"])

    def mark_state(
        self,
        client_order_id: str,
        *,
        new_state: OrderState,
        occurred_at: datetime,
        expected_states: Optional[Iterable[OrderState]] = None,
        last_error: Optional[str] = None,
        broker_status_raw: Optional[str] = None,
    ) -> OrderRecord:
        row = self._row(client_order_id)
        if row is None:
            raise OrderNotFound(f"order {client_order_id!r} not found")
        values = dict(row)
        current = OrderState(values["state"])
        expected = (
            frozenset(expected_states) if expected_states is not None else None
        )
        if expected is not None and current not in expected:
            raise InvalidOrderTransition(
                f"order {client_order_id!r} is {current.value}, "
                f"expected one of {[s.value for s in expected]}"
            )
        if new_state not in _ALLOWED_TRANSITIONS[current]:
            raise InvalidOrderTransition(
                f"cannot move order {client_order_id!r} from {current.value} "
                f"to {new_state.value}"
            )
        values["state"] = new_state.value
        values["updated_at"] = _dt(occurred_at)
        values["last_error"] = last_error
        if broker_status_raw is not None:
            values["broker_status_raw"] = broker_status_raw
        return self._write(values)

    def apply_snapshot(
        self,
        snapshot: OrderStatusSnapshot,
        *,
        fills: Iterable[Fill] = (),
        occurred_at: Optional[datetime] = None,
    ) -> OrderRecord:
        row = self._row(snapshot.client_order_id)
        if row is None:
            raise OrderNotFound(f"order {snapshot.client_order_id!r} not found")
        values = dict(row)
        current = OrderState(values["state"])
        if snapshot.state not in _ALLOWED_TRANSITIONS[current]:
            raise InvalidOrderTransition(
                f"cannot move order {snapshot.client_order_id!r} from "
                f"{current.value} to {snapshot.state.value}"
            )
        if snapshot.filled_volume < Decimal(values["filled_volume"]):
            raise InvalidOrderTransition(
                f"filled volume moved backwards for {snapshot.client_order_id!r}"
            )
        for fill in fills:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO order_fills (
                    client_order_id, fill_id, occurred_at, price, volume, commission
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    fill.client_order_id,
                    fill.fill_id,
                    _dt(fill.occurred_at),
                    str(fill.price),
                    str(fill.volume),
                    str(fill.commission),
                ),
            )
        values.update(
            {
                "venue_order_id": snapshot.broker_order_id,
                "state": snapshot.state.value,
                "filled_volume": str(snapshot.filled_volume),
                "avg_fill_price": _dec(snapshot.avg_fill_price),
                "updated_at": _dt(occurred_at or snapshot.updated_at),
                "broker_status_raw": snapshot.raw_status,
                "last_error": None,
            }
        )
        return self._write(values)

    def fills(self, client_order_id: str) -> list[Fill]:
        rows = self._conn.execute(
            "SELECT * FROM order_fills WHERE client_order_id = ? ORDER BY fill_id",
            (client_order_id,),
        ).fetchall()
        return [
            Fill(
                fill_id=row["fill_id"],
                client_order_id=row["client_order_id"],
                occurred_at=row["occurred_at"],
                price=Decimal(row["price"]),
                volume=Decimal(row["volume"]),
                commission=Decimal(row["commission"]),
            )
            for row in rows
        ]

    def record_event(
        self,
        *,
        occurred_at: datetime,
        client_order_id: str,
        action: str,
        previous_state: Optional[OrderState],
        new_state: OrderState,
        actor: str,
        detail: str = "",
        payload: Optional[dict[str, Any]] = None,
    ) -> int:
        cursor = self._conn.execute(
            """
            INSERT INTO order_events (
                occurred_at, client_order_id, action, previous_state,
                new_state, actor, detail, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _dt(occurred_at),
                client_order_id,
                action,
                previous_state.value if previous_state else None,
                new_state.value,
                actor,
                detail,
                _json(payload or {}),
            ),
        )
        self._conn.commit()
        return int(cursor.lastrowid or 0)

    def events(self, client_order_id: Optional[str] = None) -> list[dict[str, Any]]:
        if client_order_id is None:
            rows = self._conn.execute(
                "SELECT * FROM order_events ORDER BY id"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM order_events WHERE client_order_id = ? ORDER BY id",
                (client_order_id,),
            ).fetchall()
        return [
            {
                "id": int(row["id"]),
                "occurred_at": row["occurred_at"],
                "client_order_id": row["client_order_id"],
                "action": row["action"],
                "previous_state": row["previous_state"],
                "new_state": row["new_state"],
                "actor": row["actor"],
                "detail": row["detail"],
                "payload": json.loads(row["payload_json"]),
            }
            for row in rows
        ]

    def record_reconciliation(self, result: ReconciliationResult) -> int:
        cursor = self._conn.execute(
            """
            INSERT INTO reconciliations (
                occurred_at, status, source, result_json
            ) VALUES (?, ?, ?, ?)
            """,
            (
                _dt(result.occurred_at),
                result.status.value,
                result.source,
                _json(result.model_dump(mode="json")),
            ),
        )
        self._conn.commit()
        return int(cursor.lastrowid or 0)

    def last_reconciliation(self) -> Optional[ReconciliationResult]:
        row = self._conn.execute(
            "SELECT * FROM reconciliations ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return ReconciliationResult.model_validate_json(row["result_json"])

    def reconciliations(self) -> list[ReconciliationResult]:
        rows = self._conn.execute(
            "SELECT * FROM reconciliations ORDER BY id"
        ).fetchall()
        return [
            ReconciliationResult.model_validate_json(row["result_json"]) for row in rows
        ]

    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for label, table in (
            ("orders", "orders"),
            ("fills", "order_fills"),
            ("events", "order_events"),
            ("reconciliations", "reconciliations"),
        ):
            row = self._conn.execute(
                f"SELECT COUNT(*) AS n FROM {table}"
            ).fetchone()
            result[label] = int(row["n"])
        return result
