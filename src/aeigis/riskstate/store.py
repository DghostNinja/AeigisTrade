"""SQLite-backed durable risk state and one-way kill switch (Phase 9, P0-4).

This module is the only owner of the ``risk_state`` tables. The deterministic
risk engine remains pure: it consumes a ``RiskRequest`` built from this state by
``aeigis.riskstate.hydration``.

Durability / tamper properties
------------------------------
* Risk counters are persisted so a process restart cannot re-arm daily/weekly
  limits, drawdown or consecutive-loss protection.
* The kill switch is derived from an append-only event log. Database triggers
  reject UPDATE/DELETE, so once engaged it can only change through an explicit
  human-authorized RESET event that is itself audited.
* The mutable state row carries an integrity checksum. A direct out-of-band
  edit of the counters is detected on read and raises ``RiskStateTamperedError``.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Iterable, Optional

from aeigis.contracts.account import Position
from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.timestamps import ensure_utc
from aeigis.risk.hashing import stable_hash
from aeigis.riskstate.models import (
    KillSwitchAction,
    KillSwitchEvent,
    KillSwitchStatus,
    RiskStateSnapshot,
    SessionCounters,
)

ZERO = Decimal("0")

_STATE_FIELDS = (
    "equity",
    "balance",
    "peak_equity",
    "day_key",
    "realized_pnl_day",
    "week_key",
    "realized_pnl_week",
    "consecutive_losses",
    "previous_trade_volume",
    "previous_trade_risk",
    "as_of",
    "updated_at",
)

_COUNTER_FIELDS = frozenset(
    {"proposals", "approved", "rejected", "trades", "wins", "losses"}
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS risk_state (
    state_key TEXT PRIMARY KEY,
    equity TEXT NOT NULL,
    balance TEXT NOT NULL,
    peak_equity TEXT NOT NULL,
    day_key TEXT NOT NULL,
    realized_pnl_day TEXT NOT NULL,
    week_key TEXT NOT NULL,
    realized_pnl_week TEXT NOT NULL,
    consecutive_losses INTEGER NOT NULL,
    previous_trade_volume TEXT,
    previous_trade_risk TEXT,
    as_of TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    state_hash TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS risk_open_positions (
    state_key TEXT NOT NULL,
    position_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    venue TEXT NOT NULL,
    side TEXT NOT NULL,
    volume TEXT NOT NULL,
    entry_price TEXT NOT NULL,
    current_sl TEXT,
    current_tp TEXT,
    open_time TEXT NOT NULL,
    unrealized_pnl TEXT,
    PRIMARY KEY (state_key, position_id)
);

CREATE TABLE IF NOT EXISTS risk_session_counters (
    state_key TEXT NOT NULL,
    session_id TEXT NOT NULL,
    proposals INTEGER NOT NULL DEFAULT 0,
    approved INTEGER NOT NULL DEFAULT 0,
    rejected INTEGER NOT NULL DEFAULT 0,
    trades INTEGER NOT NULL DEFAULT 0,
    wins INTEGER NOT NULL DEFAULT 0,
    losses INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (state_key, session_id)
);

CREATE TABLE IF NOT EXISTS kill_switch_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    occurred_at TEXT NOT NULL,
    action TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL,
    human_authorized INTEGER NOT NULL DEFAULT 0,
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TRIGGER IF NOT EXISTS trg_kill_switch_events_no_update
BEFORE UPDATE ON kill_switch_events
BEGIN
    SELECT RAISE(ABORT, 'kill_switch_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_kill_switch_events_no_delete
BEFORE DELETE ON kill_switch_events
BEGIN
    SELECT RAISE(ABORT, 'kill_switch_events is append-only');
END;

CREATE TABLE IF NOT EXISTS mode_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    state_key TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    reason TEXT NOT NULL,
    from_mode TEXT NOT NULL,
    to_mode TEXT NOT NULL,
    human_authorized INTEGER NOT NULL DEFAULT 0,
    config_reference TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TRIGGER IF NOT EXISTS trg_mode_events_no_update
BEFORE UPDATE ON mode_events
BEGIN
    SELECT RAISE(ABORT, 'mode_events is append-only');
END;

CREATE TRIGGER IF NOT EXISTS trg_mode_events_no_delete
BEFORE DELETE ON mode_events
BEGIN
    SELECT RAISE(ABORT, 'mode_events is append-only');
END;

CREATE INDEX IF NOT EXISTS idx_risk_positions_state
    ON risk_open_positions (state_key);
CREATE INDEX IF NOT EXISTS idx_mode_events_state
    ON mode_events (state_key, id);
"""


class RiskStateError(RuntimeError):
    """Base class for durable risk-state failures."""


class RiskStateTamperedError(RiskStateError):
    """The persisted state does not match its integrity checksum."""


class KillSwitchError(RuntimeError):
    """Base class for kill-switch failures."""


class KillSwitchResetDenied(KillSwitchError):
    """A reset was attempted without an explicit human authorization event."""


class KillSwitchNotEngaged(KillSwitchError):
    """A reset was requested while the switch was already disarmed."""


def _dt(value: datetime) -> str:
    return ensure_utc(value).isoformat()


def _day_key(moment: datetime) -> str:
    return ensure_utc(moment).date().isoformat()


def _week_key(moment: datetime) -> str:
    year, week, _ = ensure_utc(moment).isocalendar()
    return f"{year}-W{week:02d}"


def _state_hash(row: dict[str, Any]) -> str:
    payload = {"state_key": row["state_key"]}
    for field in _STATE_FIELDS:
        payload[field] = row[field]
    return stable_hash(payload)


def _decimal_str(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value)


class RiskStateStore:
    """Durable risk counters, position snapshot, session counters, kill switch."""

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
        self._migrate_state_columns()
        self._conn.commit()

    def _migrate_state_columns(self) -> None:
        columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(risk_state)")
        }
        if "previous_trade_risk" not in columns:
            self._conn.execute(
                "ALTER TABLE risk_state ADD COLUMN previous_trade_risk TEXT"
            )

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "RiskStateStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --------------------------------------------------------------- state
    def _load_row(self, state_key: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM risk_state WHERE state_key = ?", (state_key,)
        ).fetchone()
        if row is None:
            return None
        values = dict(row)
        expected = values.pop("state_hash")
        observed = _state_hash(values)
        if observed != expected:
            raise RiskStateTamperedError(
                f"risk_state for {state_key!r} failed its integrity checksum"
            )
        values["state_hash"] = expected
        return values

    def _write_state(self, values: dict[str, Any]) -> None:
        row = {"state_key": values["state_key"]}
        for field in _STATE_FIELDS:
            row[field] = values[field]
        row["state_hash"] = _state_hash(row)
        self._conn.execute(
            """
            INSERT INTO risk_state (
                state_key, equity, balance, peak_equity, day_key,
                realized_pnl_day, week_key, realized_pnl_week,
                consecutive_losses, previous_trade_volume, previous_trade_risk,
                as_of, updated_at, state_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (state_key) DO UPDATE SET
                equity = excluded.equity,
                balance = excluded.balance,
                peak_equity = excluded.peak_equity,
                day_key = excluded.day_key,
                realized_pnl_day = excluded.realized_pnl_day,
                week_key = excluded.week_key,
                realized_pnl_week = excluded.realized_pnl_week,
                consecutive_losses = excluded.consecutive_losses,
                previous_trade_volume = excluded.previous_trade_volume,
                previous_trade_risk = excluded.previous_trade_risk,
                as_of = excluded.as_of,
                updated_at = excluded.updated_at,
                state_hash = excluded.state_hash
            """,
            (
                row["state_key"],
                row["equity"],
                row["balance"],
                row["peak_equity"],
                row["day_key"],
                row["realized_pnl_day"],
                row["week_key"],
                row["realized_pnl_week"],
                row["consecutive_losses"],
                row["previous_trade_volume"],
                row["previous_trade_risk"],
                row["as_of"],
                row["updated_at"],
                row["state_hash"],
            ),
        )
        self._conn.commit()

    def get_state(self, state_key: str) -> Optional[RiskStateSnapshot]:
        values = self._load_row(state_key)
        if values is None:
            return None
        return RiskStateSnapshot(
            state_key=values["state_key"],
            equity=values["equity"],
            balance=values["balance"],
            peak_equity=values["peak_equity"],
            day_key=values["day_key"],
            realized_pnl_day=values["realized_pnl_day"],
            week_key=values["week_key"],
            realized_pnl_week=values["realized_pnl_week"],
            consecutive_losses=int(values["consecutive_losses"]),
            previous_trade_volume=values["previous_trade_volume"],
            previous_trade_risk=values["previous_trade_risk"],
            open_positions=tuple(self.get_open_positions(state_key)),
            as_of=values["as_of"],
            updated_at=values["updated_at"],
        )

    def record_account_snapshot(
        self,
        state_key: str,
        *,
        equity: Decimal,
        balance: Decimal,
        as_of: datetime,
        updated_at: Optional[datetime] = None,
        peak_equity: Optional[Decimal] = None,
    ) -> RiskStateSnapshot:
        """Persist the latest account equity/balance and ratchet peak equity."""
        moment = ensure_utc(as_of)
        updated = ensure_utc(updated_at if updated_at is not None else as_of)
        equity_dec = Decimal(str(equity))
        balance_dec = Decimal(str(balance))
        peak = (
            Decimal(str(peak_equity))
            if peak_equity is not None
            else equity_dec
        )
        existing = self._load_row(state_key)
        if existing is None:
            values: dict[str, Any] = {
                "state_key": state_key,
                "equity": str(equity_dec),
                "balance": str(balance_dec),
                "peak_equity": str(max(peak, equity_dec)),
                "day_key": _day_key(moment),
                "realized_pnl_day": str(ZERO),
                "week_key": _week_key(moment),
                "realized_pnl_week": str(ZERO),
                "consecutive_losses": 0,
                "previous_trade_volume": None,
                "previous_trade_risk": None,
                "as_of": _dt(moment),
                "updated_at": _dt(updated),
            }
        else:
            values = existing
            values["equity"] = str(equity_dec)
            values["balance"] = str(balance_dec)
            values["peak_equity"] = str(
                max(Decimal(existing["peak_equity"]), peak, equity_dec)
            )
            values["as_of"] = _dt(moment)
            values["updated_at"] = _dt(updated)
        self._write_state(values)
        result = self.get_state(state_key)
        assert result is not None
        return result

    def sync_account(
        self,
        state_key: str,
        *,
        equity: Decimal,
        balance: Decimal,
        positions: Iterable[Position],
        as_of: datetime,
        updated_at: Optional[datetime] = None,
    ) -> RiskStateSnapshot:
        """Atomically refresh account figures and the open-position snapshot."""
        self.record_account_snapshot(
            state_key,
            equity=equity,
            balance=balance,
            as_of=as_of,
            updated_at=updated_at,
        )
        self.replace_positions(state_key, positions, as_of=as_of)
        snapshot = self.get_state(state_key)
        assert snapshot is not None
        return snapshot

    def record_trade_close(
        self,
        state_key: str,
        *,
        pnl: Decimal,
        volume: Optional[Decimal],
        closed_at: datetime,
        risk: Optional[Decimal] = None,
        updated_at: Optional[datetime] = None,
    ) -> RiskStateSnapshot:
        """Update realized daily/weekly P&L and the consecutive-loss streak."""
        moment = ensure_utc(closed_at)
        updated = ensure_utc(updated_at if updated_at is not None else closed_at)
        pnl_dec = Decimal(str(pnl))
        existing = self._load_row(state_key)
        if existing is None:
            existing = {
                "state_key": state_key,
                "equity": "0",
                "balance": "0",
                "peak_equity": "0",
                "day_key": _day_key(moment),
                "realized_pnl_day": str(ZERO),
                "week_key": _week_key(moment),
                "realized_pnl_week": str(ZERO),
                "consecutive_losses": 0,
                "previous_trade_volume": None,
                "previous_trade_risk": None,
                "as_of": _dt(moment),
                "updated_at": _dt(updated),
            }
        day = _day_key(moment)
        week = _week_key(moment)
        realized_day = (
            Decimal(existing["realized_pnl_day"])
            if existing["day_key"] == day
            else ZERO
        ) + pnl_dec
        realized_week = (
            Decimal(existing["realized_pnl_week"])
            if existing["week_key"] == week
            else ZERO
        ) + pnl_dec
        streak = 0 if pnl_dec > ZERO else int(existing["consecutive_losses"]) + 1
        existing.update(
            {
                "day_key": day,
                "realized_pnl_day": str(realized_day),
                "week_key": week,
                "realized_pnl_week": str(realized_week),
                "consecutive_losses": streak,
                "previous_trade_volume": _decimal_str(volume),
                "previous_trade_risk": _decimal_str(risk),
                "as_of": _dt(moment),
                "updated_at": _dt(updated),
            }
        )
        self._write_state(existing)
        result = self.get_state(state_key)
        assert result is not None
        return result

    # ----------------------------------------------------------- positions
    def replace_positions(
        self,
        state_key: str,
        positions: Iterable[Position],
        *,
        as_of: datetime,
    ) -> int:
        ensure_utc(as_of)
        rows = []
        for position in positions:
            rows.append(
                (
                    state_key,
                    position.position_id,
                    position.symbol,
                    position.venue.value,
                    position.side.value,
                    str(position.volume),
                    str(position.entry_price),
                    _decimal_str(position.current_sl),
                    _decimal_str(position.current_tp),
                    _dt(position.open_time),
                    _decimal_str(position.unrealized_pnl),
                )
            )
        with self._conn:
            self._conn.execute(
                "DELETE FROM risk_open_positions WHERE state_key = ?", (state_key,)
            )
            self._conn.executemany(
                """
                INSERT INTO risk_open_positions (
                    state_key, position_id, symbol, venue, side, volume,
                    entry_price, current_sl, current_tp, open_time,
                    unrealized_pnl
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        return len(rows)

    def get_open_positions(self, state_key: str) -> list[Position]:
        rows = self._conn.execute(
            "SELECT * FROM risk_open_positions WHERE state_key = ? ORDER BY position_id",
            (state_key,),
        ).fetchall()
        positions: list[Position] = []
        for row in rows:
            positions.append(
                Position(
                    position_id=row["position_id"],
                    symbol=row["symbol"],
                    venue=Venue(row["venue"]),
                    side=Side(row["side"]),
                    volume=Decimal(row["volume"]),
                    entry_price=Decimal(row["entry_price"]),
                    current_sl=(
                        Decimal(row["current_sl"])
                        if row["current_sl"] is not None
                        else None
                    ),
                    current_tp=(
                        Decimal(row["current_tp"])
                        if row["current_tp"] is not None
                        else None
                    ),
                    open_time=row["open_time"],
                    unrealized_pnl=(
                        Decimal(row["unrealized_pnl"])
                        if row["unrealized_pnl"] is not None
                        else None
                    ),
                )
            )
        return positions

    # ------------------------------------------------------ session counters
    def increment_session_counter(
        self,
        state_key: str,
        session_id: str,
        field: str,
        amount: int = 1,
        *,
        updated_at: datetime,
    ) -> SessionCounters:
        if field not in _COUNTER_FIELDS:
            raise ValueError(f"unknown session counter {field!r}")
        if amount < 0:
            raise ValueError("amount must be >= 0")
        moment = _dt(updated_at)
        self._conn.execute(
            f"""
            INSERT INTO risk_session_counters (
                state_key, session_id, {field}, updated_at
            ) VALUES (?, ?, ?, ?)
            ON CONFLICT (state_key, session_id) DO UPDATE SET
                {field} = {field} + excluded.{field},
                updated_at = excluded.updated_at
            """,
            (state_key, session_id, amount, moment),
        )
        self._conn.commit()
        counters = self.get_session_counters(state_key, session_id)
        assert counters is not None
        return counters

    def get_session_counters(
        self, state_key: str, session_id: str
    ) -> Optional[SessionCounters]:
        row = self._conn.execute(
            """
            SELECT * FROM risk_session_counters
            WHERE state_key = ? AND session_id = ?
            """,
            (state_key, session_id),
        ).fetchone()
        if row is None:
            return None
        return SessionCounters(
            state_key=row["state_key"],
            session_id=row["session_id"],
            proposals=int(row["proposals"]),
            approved=int(row["approved"]),
            rejected=int(row["rejected"]),
            trades=int(row["trades"]),
            wins=int(row["wins"]),
            losses=int(row["losses"]),
            updated_at=row["updated_at"],
        )

    # --------------------------------------------------------- operating mode
    @staticmethod
    def _mode_event_row(row: sqlite3.Row) -> dict[str, Any]:
        import json

        return {
            "id": int(row["id"]),
            "state_key": row["state_key"],
            "occurred_at": row["occurred_at"],
            "actor": row["actor"],
            "reason": row["reason"],
            "from_mode": row["from_mode"],
            "to_mode": row["to_mode"],
            "human_authorized": bool(row["human_authorized"]),
            "config_reference": row["config_reference"],
            "payload": json.loads(row["payload_json"]),
        }

    def append_mode_event(
        self,
        *,
        state_key: str,
        occurred_at: datetime,
        actor: str,
        reason: str,
        from_mode: str,
        to_mode: str,
        human_authorized: bool = False,
        config_reference: str = "",
        payload: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Append one immutable operating-mode transition / authorization event."""
        import json

        actor_text = str(actor).strip()
        reason_text = str(reason).strip()
        if not actor_text or not reason_text:
            raise ValueError("mode event actor and reason must not be empty")
        cursor = self._conn.execute(
            """
            INSERT INTO mode_events (
                state_key, occurred_at, actor, reason, from_mode, to_mode,
                human_authorized, config_reference, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                state_key,
                _dt(occurred_at),
                actor_text,
                reason_text,
                str(from_mode),
                str(to_mode),
                1 if human_authorized else 0,
                str(config_reference),
                json.dumps(payload or {}, sort_keys=True, default=str),
            ),
        )
        self._conn.commit()
        row = self._conn.execute(
            "SELECT * FROM mode_events WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        assert row is not None
        return self._mode_event_row(row)

    def mode_event_rows(self, state_key: Optional[str] = None) -> list[dict[str, Any]]:
        if state_key is None:
            rows = self._conn.execute(
                "SELECT * FROM mode_events ORDER BY id"
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM mode_events WHERE state_key = ? ORDER BY id",
                (state_key,),
            ).fetchall()
        return [self._mode_event_row(row) for row in rows]

    def last_mode_event_row(self, state_key: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM mode_events WHERE state_key = ? ORDER BY id DESC LIMIT 1",
            (state_key,),
        ).fetchone()
        return None if row is None else self._mode_event_row(row)

    def current_mode(self, state_key: str, default: str = "RESEARCH") -> str:
        event = self.last_mode_event_row(state_key)
        return default if event is None else str(event["to_mode"])

    # ----------------------------------------------------------- kill switch
    def _last_kill_event(self) -> Optional[KillSwitchEvent]:
        row = self._conn.execute(
            "SELECT * FROM kill_switch_events ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        import json

        return KillSwitchEvent(
            occurred_at=row["occurred_at"],
            action=KillSwitchAction(row["action"]),
            actor=row["actor"],
            reason=row["reason"],
            human_authorized=bool(row["human_authorized"]),
            payload=json.loads(row["payload_json"]),
            event_id=int(row["id"]),
        )

    def kill_switch_status(self) -> KillSwitchStatus:
        event = self._last_kill_event()
        if event is None or event.action is KillSwitchAction.RESET:
            return KillSwitchStatus(engaged=False, last_event=event)
        return KillSwitchStatus(
            engaged=True,
            since=event.occurred_at,
            engaged_by=event.actor,
            reason=event.reason,
            last_event=event,
        )

    def is_kill_switch_engaged(self) -> bool:
        return self.kill_switch_status().engaged

    def engage_kill_switch(
        self,
        *,
        actor: str,
        reason: str,
        occurred_at: datetime,
        human_authorized: bool = False,
        payload: Optional[dict[str, Any]] = None,
    ) -> KillSwitchStatus:
        """Engage the switch. Idempotent: a second engage records no new event."""
        status = self.kill_switch_status()
        if status.engaged:
            return status
        event = KillSwitchEvent(
            occurred_at=occurred_at,
            action=KillSwitchAction.ENGAGE,
            actor=actor,
            reason=reason,
            human_authorized=human_authorized,
            payload=payload or {},
        )
        self._append_kill_event(event)
        return self.kill_switch_status()

    def reset_kill_switch(
        self,
        *,
        actor: str,
        reason: str,
        occurred_at: datetime,
        human_authorized: bool = False,
        payload: Optional[dict[str, Any]] = None,
    ) -> KillSwitchStatus:
        """Explicit human reset. Requires ``human_authorized=True`` and is audited."""
        status = self.kill_switch_status()
        if not status.engaged:
            raise KillSwitchNotEngaged("kill switch is not engaged; nothing to reset")
        if not human_authorized:
            raise KillSwitchResetDenied(
                "kill-switch reset requires an explicit human authorization event"
            )
        event = KillSwitchEvent(
            occurred_at=occurred_at,
            action=KillSwitchAction.RESET,
            actor=actor,
            reason=reason,
            human_authorized=True,
            payload=payload or {},
        )
        self._append_kill_event(event)
        return self.kill_switch_status()

    def _append_kill_event(self, event: KillSwitchEvent) -> None:
        import json

        self._conn.execute(
            """
            INSERT INTO kill_switch_events (
                occurred_at, action, actor, reason, human_authorized, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                _dt(event.occurred_at),
                event.action.value,
                event.actor,
                event.reason,
                1 if event.human_authorized else 0,
                json.dumps(event.payload, sort_keys=True, default=str),
            ),
        )
        self._conn.commit()

    def kill_switch_events(self) -> list[KillSwitchEvent]:
        import json

        rows = self._conn.execute(
            "SELECT * FROM kill_switch_events ORDER BY id"
        ).fetchall()
        return [
            KillSwitchEvent(
                occurred_at=row["occurred_at"],
                action=KillSwitchAction(row["action"]),
                actor=row["actor"],
                reason=row["reason"],
                human_authorized=bool(row["human_authorized"]),
                payload=json.loads(row["payload_json"]),
                event_id=int(row["id"]),
            )
            for row in rows
        ]

    @property
    def kill_switch(self) -> "KillSwitch":
        return KillSwitch(self)


class KillSwitch:
    """Thin one-way controller over the durable append-only event log."""

    def __init__(self, store: RiskStateStore) -> None:
        self._store = store

    def status(self) -> KillSwitchStatus:
        return self._store.kill_switch_status()

    def is_engaged(self) -> bool:
        return self._store.is_kill_switch_engaged()

    def engage(
        self,
        *,
        actor: str,
        reason: str,
        occurred_at: datetime,
        human_authorized: bool = False,
        payload: Optional[dict[str, Any]] = None,
    ) -> KillSwitchStatus:
        return self._store.engage_kill_switch(
            actor=actor,
            reason=reason,
            occurred_at=occurred_at,
            human_authorized=human_authorized,
            payload=payload,
        )

    def reset(
        self,
        *,
        actor: str,
        reason: str,
        occurred_at: datetime,
        human_authorized: bool = False,
        payload: Optional[dict[str, Any]] = None,
    ) -> KillSwitchStatus:
        return self._store.reset_kill_switch(
            actor=actor,
            reason=reason,
            occurred_at=occurred_at,
            human_authorized=human_authorized,
            payload=payload,
        )

    def events(self) -> list[KillSwitchEvent]:
        return self._store.kill_switch_events()
