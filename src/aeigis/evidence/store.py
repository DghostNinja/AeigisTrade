"""SQLite storage for the continuous forward PAPER evidence accumulator.

Two durable tables are the source of truth:

* ``evals`` - one row per symbol evaluation at one closed decision candle;
* ``paper_trades`` - one row per paper setup, updated from OPEN to CLOSED as
  the trade is tracked forward.

Both tables are idempotent. Evaluations are unique by
``(symbol, timeframe, as_of)`` and paper trades are unique by
``(symbol, timeframe, setup_id)`` so re-running a cycle can never duplicate an
open trade for the same setup.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Optional, Sequence

from aeigis.backtest.models import ClosedTrade, OpenTrade
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import SymbolSpec
from aeigis.evidence.models import Evaluation

_SCHEMA = """
CREATE TABLE IF NOT EXISTS evals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    as_of TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    bias TEXT,
    trend TEXT,
    setup_found INTEGER NOT NULL,
    setup_id TEXT,
    decision TEXT NOT NULL,
    reason TEXT NOT NULL,
    entry_price TEXT,
    stop_loss TEXT,
    take_profit TEXT,
    size TEXT,
    risk_amount TEXT,
    planned_r TEXT,
    proposal_id TEXT,
    decision_id TEXT,
    created_at TEXT NOT NULL,
    UNIQUE (symbol, timeframe, as_of)
);

CREATE TABLE IF NOT EXISTS paper_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    setup_id TEXT NOT NULL,
    proposal_id TEXT NOT NULL,
    venue TEXT NOT NULL,
    side TEXT NOT NULL,
    status TEXT NOT NULL,
    opened_at TEXT NOT NULL,
    entry_time TEXT NOT NULL,
    entry_price TEXT NOT NULL,
    raw_entry_price TEXT NOT NULL,
    stop_loss TEXT NOT NULL,
    take_profit TEXT NOT NULL,
    volume TEXT NOT NULL,
    risk_amount TEXT NOT NULL,
    equity_at_entry TEXT NOT NULL,
    spread TEXT NOT NULL,
    slippage TEXT NOT NULL,
    commission_per_lot TEXT NOT NULL,
    entry_commission TEXT NOT NULL,
    session TEXT NOT NULL,
    regime TEXT NOT NULL,
    spec_json TEXT NOT NULL,
    valid_until TEXT,
    last_checked TEXT,
    last_price TEXT,
    exit_time TEXT,
    exit_price TEXT,
    raw_exit_price TEXT,
    exit_reason TEXT,
    gap_fill INTEGER,
    exit_commission TEXT,
    gross_pnl TEXT,
    net_pnl TEXT,
    swap_cost TEXT,
    r_multiple REAL,
    spread_slippage_cost TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (symbol, timeframe, setup_id)
);

CREATE INDEX IF NOT EXISTS idx_evals_symbol_time
    ON evals (symbol, as_of);
CREATE INDEX IF NOT EXISTS idx_paper_trades_status
    ON paper_trades (status, symbol);
"""


def _dt(value: datetime) -> str:
    return value.isoformat()


def _parse_dt(value: Optional[str]) -> Optional[datetime]:
    if not value:
        return None
    return datetime.fromisoformat(value)


def _dec(value: Optional[str]) -> Optional[Decimal]:
    return None if value in (None, "") else Decimal(str(value))


def _str(value: Optional[Decimal]) -> Optional[str]:
    return None if value is None else str(value)


def _int(value: Optional[bool]) -> Optional[int]:
    return None if value is None else (1 if value else 0)


def open_trade_from_row(row: dict[str, Any]) -> OpenTrade:
    """Rebuild an ``OpenTrade`` from a stored ``paper_trades`` row."""
    return OpenTrade(
        trade_id=row["trade_id"],
        proposal_id=row["proposal_id"],
        setup_id=row["setup_id"],
        symbol=row["symbol"],
        venue=Venue(row["venue"]),
        side=Side(row["side"]),
        setup_timeframe=Timeframe(row["timeframe"]),
        volume=Decimal(row["volume"]),
        entry_price=Decimal(row["entry_price"]),
        raw_entry_price=Decimal(row["raw_entry_price"]),
        stop_loss=Decimal(row["stop_loss"]),
        take_profit=Decimal(row["take_profit"]),
        entry_time=_parse_dt(row["entry_time"]),
        entry_commission=Decimal(row["entry_commission"]),
        risk_amount=Decimal(row["risk_amount"]),
        equity_at_entry=Decimal(row["equity_at_entry"]),
        session=row["session"],
        regime=row["regime"],
        spread=Decimal(row["spread"]),
        slippage=Decimal(row["slippage"]),
    )


def closed_trade_from_row(row: dict[str, Any]) -> ClosedTrade:
    """Rebuild a ``ClosedTrade`` from a stored ``paper_trades`` row."""
    return ClosedTrade(
        trade_id=row["trade_id"],
        proposal_id=row["proposal_id"],
        setup_id=row["setup_id"],
        symbol=row["symbol"],
        venue=Venue(row["venue"]),
        side=Side(row["side"]),
        setup_timeframe=Timeframe(row["timeframe"]),
        volume=Decimal(row["volume"]),
        entry_price=Decimal(row["entry_price"]),
        raw_entry_price=Decimal(row["raw_entry_price"]),
        stop_loss=Decimal(row["stop_loss"]),
        take_profit=Decimal(row["take_profit"]),
        entry_time=_parse_dt(row["entry_time"]),
        exit_time=_parse_dt(row["exit_time"]),
        exit_price=Decimal(row["exit_price"]),
        raw_exit_price=Decimal(row["raw_exit_price"]),
        exit_reason=row["exit_reason"] or "UNKNOWN",
        gap_fill=bool(row["gap_fill"]),
        entry_commission=Decimal(row["entry_commission"]),
        exit_commission=Decimal(row["exit_commission"] or "0"),
        gross_pnl=Decimal(row["gross_pnl"] or "0"),
        net_pnl=Decimal(row["net_pnl"] or "0"),
        risk_amount=Decimal(row["risk_amount"]),
        r_multiple=row["r_multiple"],
        equity_at_entry=Decimal(row["equity_at_entry"]),
        session=row["session"],
        regime=row["regime"],
        spread=Decimal(row["spread"]),
        slippage=Decimal(row["slippage"]),
        spread_slippage_cost=Decimal(row["spread_slippage_cost"] or "0"),
        swap_cost=Decimal(row["swap_cost"] or "0"),
    )


def spec_from_row(row: dict[str, Any]) -> SymbolSpec:
    """Rebuild a ``SymbolSpec`` from a stored ``spec_json`` payload."""
    return SymbolSpec.model_validate_json(row["spec_json"])


class EvidenceStore:
    """Append/upsert SQLite ledger for evidence evaluations and paper trades."""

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

    def __enter__(self) -> "EvidenceStore":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # ------------------------------------------------------------ evaluations
    def record_evaluation(self, record: Evaluation, *, created_at: datetime) -> bool:
        """Insert an evaluation once. Returns True when the row is new."""
        cursor = self._conn.execute(
            """
            INSERT INTO evals (
                as_of, symbol, timeframe, bias, trend, setup_found, setup_id,
                decision, reason, entry_price, stop_loss, take_profit, size,
                risk_amount, planned_r, proposal_id, decision_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (symbol, timeframe, as_of) DO NOTHING
            """,
            (
                _dt(record.as_of),
                record.symbol,
                record.timeframe,
                record.bias,
                record.trend,
                _int(record.setup_found),
                record.setup_id,
                record.decision,
                record.reason,
                _str(record.entry_price),
                _str(record.stop_loss),
                _str(record.take_profit),
                _str(record.size),
                _str(record.risk_amount),
                _str(record.planned_r),
                record.proposal_id,
                record.decision_id,
                _dt(created_at),
            ),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def has_setup(self, symbol: str, timeframe: str, setup_id: str) -> bool:
        row = self._conn.execute(
            """
            SELECT 1 FROM paper_trades
            WHERE symbol = ? AND timeframe = ? AND setup_id = ?
            LIMIT 1
            """,
            (symbol, timeframe, setup_id),
        ).fetchone()
        return row is not None

    def setup_keys(self) -> set[tuple[str, str, str]]:
        rows = self._conn.execute(
            "SELECT symbol, timeframe, setup_id FROM paper_trades"
        ).fetchall()
        return {
            (row["symbol"], row["timeframe"], row["setup_id"]) for row in rows
        }

    # ------------------------------------------------------------ paper trades
    def open_trade(
        self,
        trade: OpenTrade,
        *,
        spec: SymbolSpec,
        commission_per_lot: Decimal,
        valid_until: Optional[datetime],
        opened_at: datetime,
        last_price: Optional[Decimal] = None,
    ) -> bool:
        """Insert an OPEN paper trade once. Returns True when the row is new."""
        cursor = self._conn.execute(
            """
            INSERT INTO paper_trades (
                trade_id, symbol, timeframe, setup_id, proposal_id, venue, side,
                status, opened_at, entry_time, entry_price, raw_entry_price,
                stop_loss, take_profit, volume, risk_amount, equity_at_entry,
                spread, slippage, commission_per_lot, entry_commission, session,
                regime, spec_json, valid_until, last_checked, last_price,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, ?, ?, ?, ?, ?, ?, ?, ?,
                      ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (symbol, timeframe, setup_id) DO NOTHING
            """,
            (
                trade.trade_id,
                trade.symbol,
                trade.setup_timeframe.value,
                trade.setup_id,
                trade.proposal_id,
                trade.venue.value,
                trade.side.value,
                _dt(opened_at),
                _dt(trade.entry_time),
                str(trade.entry_price),
                str(trade.raw_entry_price),
                str(trade.stop_loss),
                str(trade.take_profit),
                str(trade.volume),
                str(trade.risk_amount),
                str(trade.equity_at_entry),
                str(trade.spread),
                str(trade.slippage),
                str(commission_per_lot),
                str(trade.entry_commission),
                trade.session,
                trade.regime,
                spec.model_dump_json(),
                _dt(valid_until) if valid_until is not None else None,
                _dt(trade.entry_time),
                _str(last_price if last_price is not None else trade.entry_price),
                _dt(opened_at),
                _dt(opened_at),
            ),
        )
        self._conn.commit()
        return cursor.rowcount > 0

    def mark_open_trade(
        self,
        symbol: str,
        timeframe: str,
        setup_id: str,
        *,
        last_checked: datetime,
        last_price: Decimal,
        updated_at: datetime,
    ) -> None:
        self._conn.execute(
            """
            UPDATE paper_trades SET
                last_checked = ?, last_price = ?, updated_at = ?
            WHERE symbol = ? AND timeframe = ? AND setup_id = ? AND status = 'OPEN'
            """,
            (
                _dt(last_checked),
                str(last_price),
                _dt(updated_at),
                symbol,
                timeframe,
                setup_id,
            ),
        )
        self._conn.commit()

    def close_trade(
        self,
        trade: ClosedTrade,
        *,
        updated_at: datetime,
    ) -> None:
        """Mark an existing OPEN paper trade CLOSED and store its outcome."""
        cursor = self._conn.execute(
            """
            UPDATE paper_trades SET
                status = 'CLOSED',
                exit_time = ?,
                exit_price = ?,
                raw_exit_price = ?,
                exit_reason = ?,
                gap_fill = ?,
                exit_commission = ?,
                gross_pnl = ?,
                net_pnl = ?,
                swap_cost = ?,
                r_multiple = ?,
                spread_slippage_cost = ?,
                last_checked = ?,
                last_price = ?,
                updated_at = ?
            WHERE symbol = ? AND timeframe = ? AND setup_id = ?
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
                str(trade.swap_cost),
                trade.r_multiple,
                str(trade.spread_slippage_cost),
                _dt(trade.exit_time),
                str(trade.exit_price),
                _dt(updated_at),
                trade.symbol,
                trade.setup_timeframe.value,
                trade.setup_id,
            ),
        )
        if cursor.rowcount == 0:
            self._insert_closed(trade, updated_at=updated_at)
        self._conn.commit()

    def _insert_closed(self, trade: ClosedTrade, *, updated_at: datetime) -> None:
        """Insert a fully closed row when no OPEN row was recorded."""
        self._conn.execute(
            """
            INSERT OR IGNORE INTO paper_trades (
                trade_id, symbol, timeframe, setup_id, proposal_id, venue, side,
                status, opened_at, entry_time, entry_price, raw_entry_price,
                stop_loss, take_profit, volume, risk_amount, equity_at_entry,
                spread, slippage, commission_per_lot, entry_commission, session,
                regime, spec_json, valid_until, last_checked, last_price,
                exit_time, exit_price, raw_exit_price, exit_reason, gap_fill,
                exit_commission, gross_pnl, net_pnl, swap_cost, r_multiple,
                spread_slippage_cost, created_at, updated_at
            ) VALUES (
                :trade_id, :symbol, :timeframe, :setup_id, :proposal_id,
                :venue, :side, 'CLOSED', :entry_time, :entry_time,
                :entry_price, :raw_entry_price, :stop_loss, :take_profit,
                :volume, :risk_amount, :equity_at_entry, :spread, :slippage,
                '0', :entry_commission, :session, :regime, '{}', NULL,
                :exit_time, :exit_price, :exit_time, :exit_price,
                :raw_exit_price, :exit_reason, :gap_fill, :exit_commission,
                :gross_pnl, :net_pnl, :swap_cost, :r_multiple,
                :spread_slippage_cost, :updated_at, :updated_at
            )
            """,
            {
                "trade_id": trade.trade_id,
                "symbol": trade.symbol,
                "timeframe": trade.setup_timeframe.value,
                "setup_id": trade.setup_id,
                "proposal_id": trade.proposal_id,
                "venue": trade.venue.value,
                "side": trade.side.value,
                "entry_time": _dt(trade.entry_time),
                "entry_price": str(trade.entry_price),
                "raw_entry_price": str(trade.raw_entry_price),
                "stop_loss": str(trade.stop_loss),
                "take_profit": str(trade.take_profit),
                "volume": str(trade.volume),
                "risk_amount": str(trade.risk_amount),
                "equity_at_entry": str(trade.equity_at_entry),
                "spread": str(trade.spread),
                "slippage": str(trade.slippage),
                "entry_commission": str(trade.entry_commission),
                "session": trade.session,
                "regime": trade.regime,
                "exit_time": _dt(trade.exit_time),
                "exit_price": str(trade.exit_price),
                "raw_exit_price": str(trade.raw_exit_price),
                "exit_reason": trade.exit_reason,
                "gap_fill": _int(trade.gap_fill),
                "exit_commission": str(trade.exit_commission),
                "gross_pnl": str(trade.gross_pnl),
                "net_pnl": str(trade.net_pnl),
                "swap_cost": str(trade.swap_cost),
                "r_multiple": trade.r_multiple,
                "spread_slippage_cost": str(trade.spread_slippage_cost),
                "updated_at": _dt(updated_at),
            },
        )

    # ---------------------------------------------------------------- queries
    def _rows(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        rows = self._conn.execute(sql, params).fetchall()
        return [dict(row) for row in rows]

    def evaluations(self, symbol: Optional[str] = None) -> list[dict[str, Any]]:
        if symbol is None:
            return self._rows("SELECT * FROM evals ORDER BY as_of, symbol")
        return self._rows(
            "SELECT * FROM evals WHERE symbol = ? ORDER BY as_of", (symbol,)
        )

    def all_trades(self, symbol: Optional[str] = None) -> list[dict[str, Any]]:
        if symbol is None:
            return self._rows("SELECT * FROM paper_trades ORDER BY entry_time, id")
        return self._rows(
            "SELECT * FROM paper_trades WHERE symbol = ? ORDER BY entry_time, id",
            (symbol,),
        )

    def open_trades(self, symbol: Optional[str] = None) -> list[dict[str, Any]]:
        if symbol is None:
            return self._rows(
                "SELECT * FROM paper_trades WHERE status = 'OPEN' ORDER BY entry_time, id"
            )
        return self._rows(
            "SELECT * FROM paper_trades WHERE status = 'OPEN' AND symbol = ? "
            "ORDER BY entry_time, id",
            (symbol,),
        )

    def closed_trades(self, symbol: Optional[str] = None) -> list[dict[str, Any]]:
        if symbol is None:
            return self._rows(
                "SELECT * FROM paper_trades WHERE status = 'CLOSED' "
                "ORDER BY exit_time, id"
            )
        return self._rows(
            "SELECT * FROM paper_trades WHERE status = 'CLOSED' AND symbol = ? "
            "ORDER BY exit_time, id",
            (symbol,),
        )

    def counts(self) -> dict[str, int]:
        eval_row = self._conn.execute("SELECT COUNT(*) AS n FROM evals").fetchone()
        total_row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM paper_trades"
        ).fetchone()
        open_row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM paper_trades WHERE status = 'OPEN'"
        ).fetchone()
        closed_row = self._conn.execute(
            "SELECT COUNT(*) AS n FROM paper_trades WHERE status = 'CLOSED'"
        ).fetchone()
        return {
            "evaluations": int(eval_row["n"]),
            "paper_trades": int(total_row["n"]),
            "open_trades": int(open_row["n"]),
            "closed_trades": int(closed_row["n"]),
        }

    def metadata(self) -> dict[str, Optional[str]]:
        """First/last evaluation timestamps and the newest update time."""
        first = self._conn.execute("SELECT MIN(as_of) AS v FROM evals").fetchone()
        last = self._conn.execute("SELECT MAX(as_of) AS v FROM evals").fetchone()
        updated = self._conn.execute(
            "SELECT MAX(updated_at) AS v FROM paper_trades"
        ).fetchone()
        return {
            "first_evaluation": first["v"],
            "last_evaluation": last["v"],
            "last_trade_update": updated["v"],
        }
