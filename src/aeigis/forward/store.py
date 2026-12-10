"""SQLite forward-testing journal — the forward session's source of truth.

A dedicated forward schema records every evaluation, confirmed signal, risk
decision, paper entry/exit, missed opportunity and running equity point. This
module is the only part of ``aeigis.forward`` that touches SQLite. It never
places orders and never talks to a venue.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional, Sequence

from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.models import ClosedTrade, EquityPoint, OpenTrade
from aeigis.forward.models import (
    DecisionRecord,
    EvaluationRecord,
    MissedRecord,
    SignalRecord,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS forward_sessions (
    session_id TEXT PRIMARY KEY,
    mode TEXT NOT NULL,
    symbols TEXT NOT NULL,
    initial_balance TEXT NOT NULL,
    smc_config_hash TEXT NOT NULL,
    risk_config_hash TEXT NOT NULL,
    backtest_config_hash TEXT NOT NULL,
    execution_config_json TEXT NOT NULL,
    engine_version TEXT NOT NULL,
    data_start TEXT,
    data_end TEXT,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS forward_evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    as_of TEXT NOT NULL,
    symbol TEXT NOT NULL,
    bias TEXT,
    trend TEXT,
    setup_id TEXT,
    setup_valid INTEGER,
    entry_confirmed INTEGER NOT NULL,
    reached_zone INTEGER NOT NULL,
    rejection_ok INTEGER NOT NULL,
    spread_ok INTEGER,
    volatility_ok INTEGER,
    reasons_json TEXT NOT NULL,
    proposal_id TEXT,
    UNIQUE (session_id, as_of, symbol)
);

CREATE TABLE IF NOT EXISTS forward_signals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    signal_id TEXT NOT NULL,
    as_of TEXT NOT NULL,
    symbol TEXT NOT NULL,
    venue TEXT NOT NULL,
    side TEXT NOT NULL,
    setup_id TEXT NOT NULL,
    setup_timeframe TEXT NOT NULL,
    direction TEXT NOT NULL,
    bias TEXT NOT NULL,
    entry_price TEXT NOT NULL,
    stop_loss TEXT NOT NULL,
    take_profit TEXT NOT NULL,
    ob_low TEXT NOT NULL,
    ob_high TEXT NOT NULL,
    reward_multiple TEXT NOT NULL,
    rationale_json TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    UNIQUE (session_id, signal_id)
);

CREATE TABLE IF NOT EXISTS forward_decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    decision_id TEXT NOT NULL,
    signal_id TEXT,
    as_of TEXT NOT NULL,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    approved INTEGER NOT NULL,
    outcome TEXT NOT NULL,
    final_volume TEXT,
    monetary_risk TEXT,
    effective_rr TEXT,
    failed_checks_json TEXT NOT NULL,
    reasons_json TEXT NOT NULL,
    checks_json TEXT NOT NULL,
    total_cost TEXT NOT NULL,
    input_hash TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    UNIQUE (session_id, decision_id)
);

CREATE TABLE IF NOT EXISTS forward_paper_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    trade_id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    setup_id TEXT NOT NULL,
    signal_id TEXT,
    decision_id TEXT,
    symbol TEXT NOT NULL,
    venue TEXT NOT NULL,
    side TEXT NOT NULL,
    setup_timeframe TEXT NOT NULL,
    volume TEXT NOT NULL,
    entry_price TEXT NOT NULL,
    raw_entry_price TEXT NOT NULL,
    stop_loss TEXT NOT NULL,
    take_profit TEXT NOT NULL,
    entry_time TEXT NOT NULL,
    entry_commission TEXT NOT NULL,
    spread TEXT NOT NULL,
    slippage TEXT NOT NULL,
    equity_at_entry TEXT NOT NULL,
    session_tag TEXT NOT NULL,
    regime TEXT NOT NULL,
    status TEXT NOT NULL,
    exit_time TEXT,
    exit_price TEXT,
    raw_exit_price TEXT,
    exit_reason TEXT,
    gap_fill INTEGER,
    exit_commission TEXT,
    gross_pnl TEXT,
    net_pnl TEXT,
    risk_amount TEXT,
    r_multiple REAL,
    spread_slippage_cost TEXT,
    UNIQUE (session_id, trade_id)
);

CREATE TABLE IF NOT EXISTS forward_missed (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    dedupe_key TEXT NOT NULL,
    as_of TEXT NOT NULL,
    symbol TEXT NOT NULL,
    setup_id TEXT,
    proposal_id TEXT,
    decision_id TEXT,
    side TEXT,
    entry_price TEXT,
    stop_loss TEXT,
    take_profit TEXT,
    reason_code TEXT NOT NULL,
    detail TEXT NOT NULL,
    UNIQUE (session_id, dedupe_key)
);

CREATE TABLE IF NOT EXISTS forward_equity (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    as_of TEXT NOT NULL,
    balance TEXT NOT NULL,
    equity TEXT NOT NULL,
    open_positions INTEGER NOT NULL,
    realized_pnl TEXT NOT NULL,
    drawdown_pct REAL NOT NULL,
    UNIQUE (session_id, as_of)
);

CREATE INDEX IF NOT EXISTS idx_forward_eval_session_time
    ON forward_evaluations (session_id, as_of);
CREATE INDEX IF NOT EXISTS idx_forward_signal_session_time
    ON forward_signals (session_id, as_of);
CREATE INDEX IF NOT EXISTS idx_forward_decision_session_time
    ON forward_decisions (session_id, as_of);
CREATE INDEX IF NOT EXISTS idx_forward_missed_session_time
    ON forward_missed (session_id, as_of);
"""


def _dt(value: datetime) -> str:
    return value.isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str, ensure_ascii=False)


def _int(value: Optional[bool]) -> Optional[int]:
    return None if value is None else (1 if value else 0)


class ForwardLog:
    """SQLite-backed append/upsert ledger for paper sessions."""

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

    def __enter__(self) -> "ForwardLog":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --------------------------------------------------------------- sessions
    def start_session(
        self,
        *,
        session_id: str,
        mode: str,
        config: BacktestConfig,
        symbols: Sequence[str],
        data_start: datetime,
        data_end: datetime,
        created_at: datetime,
        status: str = "RUNNING",
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO forward_sessions (
                session_id, mode, symbols, initial_balance, smc_config_hash,
                risk_config_hash, backtest_config_hash, execution_config_json,
                engine_version, data_start, data_end, created_at, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id) DO UPDATE SET
                data_start = excluded.data_start,
                data_end = excluded.data_end,
                status = excluded.status
            """,
            (
                session_id,
                mode,
                ",".join(symbols),
                str(config.initial_balance),
                config.smc_config_hash,
                config.risk_config_hash,
                config.config_hash,
                _json(config.execution.model_dump(mode="json")),
                _engine_version(),
                _dt(data_start),
                _dt(data_end),
                _dt(created_at),
                status,
            ),
        )
        self._conn.commit()

    def finish_session(
        self,
        session_id: str,
        *,
        data_end: datetime,
        status: str = "COMPLETED",
    ) -> None:
        self._conn.execute(
            "UPDATE forward_sessions SET data_end = ?, status = ? WHERE session_id = ?",
            (_dt(data_end), status, session_id),
        )
        self._conn.commit()

    def get_session(self, session_id: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            "SELECT * FROM forward_sessions WHERE session_id = ?", (session_id,)
        ).fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------ evaluations
    def record_evaluation(self, session_id: str, record: EvaluationRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO forward_evaluations (
                session_id, as_of, symbol, bias, trend, setup_id, setup_valid,
                entry_confirmed, reached_zone, rejection_ok, spread_ok,
                volatility_ok, reasons_json, proposal_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id, as_of, symbol) DO UPDATE SET
                bias = excluded.bias,
                trend = excluded.trend,
                setup_id = excluded.setup_id,
                setup_valid = excluded.setup_valid,
                entry_confirmed = excluded.entry_confirmed,
                reached_zone = excluded.reached_zone,
                rejection_ok = excluded.rejection_ok,
                spread_ok = excluded.spread_ok,
                volatility_ok = excluded.volatility_ok,
                reasons_json = excluded.reasons_json,
                proposal_id = excluded.proposal_id
            """,
            (
                session_id,
                _dt(record.as_of),
                record.symbol,
                record.bias,
                record.trend,
                record.setup_id,
                _int(record.setup_valid),
                _int(record.entry_confirmed),
                _int(record.reached_zone),
                _int(record.rejection_ok),
                _int(record.spread_ok),
                _int(record.volatility_ok),
                _json(list(record.reasons)),
                record.proposal_id,
            ),
        )
        self._conn.commit()

    # ---------------------------------------------------------------- signals
    def record_signal(self, session_id: str, record: SignalRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO forward_signals (
                session_id, signal_id, as_of, symbol, venue, side, setup_id,
                setup_timeframe, direction, bias, entry_price, stop_loss,
                take_profit, ob_low, ob_high, reward_multiple, rationale_json,
                proposal_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id, signal_id) DO UPDATE SET
                proposal_id = excluded.proposal_id
            """,
            (
                session_id,
                record.signal_id,
                _dt(record.as_of),
                record.symbol,
                record.venue.value,
                record.side.value,
                record.setup_id,
                record.setup_timeframe.value,
                record.direction,
                record.bias,
                str(record.entry_price),
                str(record.stop_loss),
                str(record.take_profit),
                str(record.ob_low),
                str(record.ob_high),
                str(record.reward_multiple),
                _json(list(record.rationale)),
                record.proposal_id,
            ),
        )
        self._conn.commit()

    # -------------------------------------------------------------- decisions
    def record_decision(
        self,
        session_id: str,
        record: DecisionRecord,
        signal_id: Optional[str] = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO forward_decisions (
                session_id, decision_id, signal_id, as_of, symbol, side,
                proposal_id, approved, outcome, final_volume, monetary_risk,
                effective_rr, failed_checks_json, reasons_json, checks_json,
                total_cost, input_hash, config_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id, decision_id) DO UPDATE SET
                approved = excluded.approved,
                outcome = excluded.outcome,
                final_volume = excluded.final_volume
            """,
            (
                session_id,
                record.decision_id,
                signal_id,
                _dt(record.as_of),
                record.symbol,
                record.side.value,
                record.proposal_id,
                _int(record.approved),
                record.outcome,
                _str(record.final_volume),
                _str(record.monetary_risk),
                _str(record.effective_rr),
                _json(list(record.failed_checks)),
                _json(list(record.reasons)),
                _json(list(record.checks)),
                str(record.total_cost),
                record.input_hash,
                record.config_hash,
            ),
        )
        self._conn.commit()

    # ----------------------------------------------------------------- trades
    def record_entry(
        self,
        session_id: str,
        trade: OpenTrade,
        *,
        signal_id: Optional[str] = None,
        decision_id: Optional[str] = None,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO forward_paper_trades (
                session_id, trade_id, proposal_id, setup_id, signal_id,
                decision_id, symbol, venue, side, setup_timeframe, volume,
                entry_price, raw_entry_price, stop_loss, take_profit, entry_time,
                entry_commission, spread, slippage, equity_at_entry, session_tag,
                regime, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id, trade_id) DO UPDATE SET
                volume = excluded.volume,
                entry_price = excluded.entry_price,
                stop_loss = excluded.stop_loss,
                take_profit = excluded.take_profit
            """,
            (
                session_id,
                trade.trade_id,
                trade.proposal_id,
                trade.setup_id,
                signal_id,
                decision_id,
                trade.symbol,
                trade.venue.value,
                trade.side.value,
                trade.setup_timeframe.value,
                str(trade.volume),
                str(trade.entry_price),
                str(trade.raw_entry_price),
                str(trade.stop_loss),
                str(trade.take_profit),
                _dt(trade.entry_time),
                str(trade.entry_commission),
                str(trade.spread),
                str(trade.slippage),
                str(trade.equity_at_entry),
                trade.session,
                trade.regime,
                "OPEN",
            ),
        )
        self._conn.commit()

    def record_exit(self, session_id: str, trade: ClosedTrade) -> None:
        cursor = self._conn.execute(
            """
            UPDATE forward_paper_trades SET
                status = 'CLOSED',
                exit_time = ?,
                exit_price = ?,
                raw_exit_price = ?,
                exit_reason = ?,
                gap_fill = ?,
                exit_commission = ?,
                gross_pnl = ?,
                net_pnl = ?,
                risk_amount = ?,
                r_multiple = ?,
                spread_slippage_cost = ?
            WHERE session_id = ? AND trade_id = ?
            """,
            (
                _dt(trade.exit_time),
                str(trade.exit_price),
                str(trade.raw_exit_price),
                trade.exit_reason,
                _int(trade.gap_fill),
                str(trade.exit_commission),
                str(trade.gross_pnl),
                str(trade.net_pnl),
                str(trade.risk_amount),
                trade.r_multiple,
                str(trade.spread_slippage_cost),
                session_id,
                trade.trade_id,
            ),
        )
        if cursor.rowcount == 0:
            self._insert_closed(session_id, trade)
        self._conn.commit()

    def _insert_closed(self, session_id: str, trade: ClosedTrade) -> None:
        self._conn.execute(
            """
            INSERT OR IGNORE INTO forward_paper_trades (
                session_id, trade_id, proposal_id, setup_id, symbol, venue, side,
                setup_timeframe, volume, entry_price, raw_entry_price, stop_loss,
                take_profit, entry_time, entry_commission, spread, slippage,
                equity_at_entry, session_tag, regime, status, exit_time,
                exit_price, raw_exit_price, exit_reason, gap_fill,
                exit_commission, gross_pnl, net_pnl, risk_amount, r_multiple,
                spread_slippage_cost
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'CLOSED',
                      ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                session_id,
                trade.trade_id,
                trade.proposal_id,
                trade.setup_id,
                trade.symbol,
                trade.venue.value,
                trade.side.value,
                trade.setup_timeframe.value,
                str(trade.volume),
                str(trade.entry_price),
                str(trade.raw_entry_price),
                str(trade.stop_loss),
                str(trade.take_profit),
                _dt(trade.entry_time),
                str(trade.entry_commission),
                str(trade.spread),
                str(trade.slippage),
                str(trade.equity_at_entry),
                trade.session,
                trade.regime,
                _dt(trade.exit_time),
                str(trade.exit_price),
                str(trade.raw_exit_price),
                trade.exit_reason,
                _int(trade.gap_fill),
                str(trade.exit_commission),
                str(trade.gross_pnl),
                str(trade.net_pnl),
                str(trade.risk_amount),
                trade.r_multiple,
                str(trade.spread_slippage_cost),
            ),
        )

    # ----------------------------------------------------------------- missed
    def record_missed(self, session_id: str, record: MissedRecord) -> None:
        dedupe = "|".join(
            [
                _dt(record.as_of),
                record.symbol,
                record.reason_code,
                record.setup_id or "",
                record.proposal_id or "",
            ]
        )
        self._conn.execute(
            """
            INSERT INTO forward_missed (
                session_id, dedupe_key, as_of, symbol, setup_id, proposal_id,
                decision_id, side, entry_price, stop_loss, take_profit,
                reason_code, detail
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id, dedupe_key) DO UPDATE SET
                detail = excluded.detail
            """,
            (
                session_id,
                dedupe,
                _dt(record.as_of),
                record.symbol,
                record.setup_id,
                record.proposal_id,
                record.decision_id,
                record.side.value if record.side is not None else None,
                _str(record.entry_price),
                _str(record.stop_loss),
                _str(record.take_profit),
                record.reason_code,
                record.detail,
            ),
        )
        self._conn.commit()

    # ---------------------------------------------------------------- equity
    def record_equity(self, session_id: str, point: EquityPoint) -> None:
        self._conn.execute(
            """
            INSERT INTO forward_equity (
                session_id, as_of, balance, equity, open_positions,
                realized_pnl, drawdown_pct
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (session_id, as_of) DO UPDATE SET
                balance = excluded.balance,
                equity = excluded.equity,
                open_positions = excluded.open_positions,
                realized_pnl = excluded.realized_pnl,
                drawdown_pct = excluded.drawdown_pct
            """,
            (
                session_id,
                _dt(point.time),
                str(point.balance),
                str(point.equity),
                point.open_positions,
                str(point.realized_pnl),
                point.drawdown_pct,
            ),
        )
        self._conn.commit()

    # --------------------------------------------------------------- queries
    def counts(self, session_id: Optional[str] = None) -> dict[str, int]:
        tables = {
            "evaluations": "forward_evaluations",
            "signals": "forward_signals",
            "decisions": "forward_decisions",
            "trades": "forward_paper_trades",
            "missed": "forward_missed",
            "equity": "forward_equity",
        }
        result: dict[str, int] = {}
        for label, table in tables.items():
            if session_id is None:
                row = self._conn.execute(
                    f"SELECT COUNT(*) AS n FROM {table}"
                ).fetchone()
            else:
                row = self._conn.execute(
                    f"SELECT COUNT(*) AS n FROM {table} WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
            result[label] = int(row["n"])
        return result

    def _rows(self, table: str, session_id: str, order: str = "id") -> list[dict[str, Any]]:
        rows = self._conn.execute(
            f"SELECT * FROM {table} WHERE session_id = ? ORDER BY {order}",
            (session_id,),
        ).fetchall()
        return [dict(row) for row in rows]

    def get_evaluations(self, session_id: str) -> list[dict[str, Any]]:
        return self._rows("forward_evaluations", session_id, "as_of, symbol")

    def get_signals(self, session_id: str) -> list[dict[str, Any]]:
        return self._rows("forward_signals", session_id, "as_of, signal_id")

    def get_decisions(self, session_id: str) -> list[dict[str, Any]]:
        return self._rows("forward_decisions", session_id, "as_of, decision_id")

    def get_trades(self, session_id: str) -> list[dict[str, Any]]:
        return self._rows("forward_paper_trades", session_id, "entry_time, trade_id")

    def get_missed(self, session_id: str) -> list[dict[str, Any]]:
        return self._rows("forward_missed", session_id, "as_of, symbol")

    def get_equity(self, session_id: str) -> list[dict[str, Any]]:
        return self._rows("forward_equity", session_id, "as_of")


def _str(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value)


def _engine_version() -> str:
    from aeigis.forward.engine import ENGINE_VERSION

    return ENGINE_VERSION
