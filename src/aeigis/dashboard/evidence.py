"""Read only evidence ledger loading and aggregation for the dashboard.

The live evidence recorder writes ``data/evidence.db`` with ``evals`` and
``paper_trades`` tables. This module opens that database read only and turns it
into one JSON safe payload for the HTML dashboard. A missing or empty database
returns a zeroed payload instead of raising.
"""
from __future__ import annotations

import os
import sqlite3
import urllib.parse
from pathlib import Path
from typing import Any, Optional

DEFAULT_EVIDENCE_DB = Path("data/evidence.db")
DASH_CHARS = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")
DECISION_KEYS = ("TRADE", "NO_TRADE", "REJECTED", "MARKET_CLOSED", "STALE_DATA")
RECENT_EVALUATION_LIMIT = 50


def resolve_evidence_db_path(db: Optional[str | Path] = None) -> Path:
    """Resolve the evidence path: explicit argument, env override, then default."""
    if db is not None:
        return Path(db).expanduser()
    env_path = os.environ.get("AEIGIS_EVIDENCE_DB")
    if env_path:
        return Path(env_path).expanduser()
    return DEFAULT_EVIDENCE_DB


def _connect_readonly(path: Path) -> sqlite3.Connection:
    uri_path = urllib.parse.quote(path.resolve().as_posix(), safe="/:")
    conn = sqlite3.connect(f"file:{uri_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=2000")
    return conn


def _clean_text(value: object) -> str:
    text = "" if value is None else str(value)
    for char in DASH_CHARS:
        text = text.replace(char, "-")
    return text


def _text(value: object, default: str = "") -> str:
    text = _clean_text(value).strip()
    return text if text else default


def _num(value: object) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _int(value: object) -> int:
    number = _num(value)
    return 0 if number is None else int(number)


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _rows(conn: sqlite3.Connection, sql: str) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(sql).fetchall()]


def _decision_bucket(decision: object, reason: object) -> str:
    value = _text(decision).upper()
    if value == "TRADE":
        return "TRADE"
    if value == "REJECTED":
        return "REJECTED"
    if value == "NO_TRADE":
        text = _text(reason).lower()
        if text.startswith("market closed"):
            return "MARKET_CLOSED"
        if text.startswith("stale data"):
            return "STALE_DATA"
        return "NO_TRADE"
    return value or "UNKNOWN"


def _empty_decisions() -> dict[str, int]:
    return {key: 0 for key in DECISION_KEYS}


def _empty_payload() -> dict[str, Any]:
    return {
        "available": False,
        "message": "",
        "source_db": "",
        "totals": {
            "evaluations": 0,
            "setups": 0,
            "no_setup": 0,
            "decisions": _empty_decisions(),
        },
        "paper_trades": {"total": 0, "open": 0, "closed": 0},
        "performance": {
            "net_pnl": 0.0,
            "win_rate": None,
            "wins": 0,
            "losses": 0,
            "breakeven": 0,
            "closed": 0,
        },
        "recent_evaluations": [],
        "open_trades": [],
        "by_symbol": [],
        "first_evaluation": None,
        "last_evaluation": None,
        "last_trade_update": None,
    }


def _recent_evaluation(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "as_of": _text(row.get("as_of")),
        "symbol": _text(row.get("symbol"), "UNKNOWN"),
        "timeframe": _text(row.get("timeframe")),
        "bias": _text(row.get("bias")),
        "decision": _text(row.get("decision"), "UNKNOWN"),
        "reason": _text(row.get("reason")),
        "setup_found": _int(row.get("setup_found")) == 1,
    }


def _open_trade(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "symbol": _text(row.get("symbol"), "UNKNOWN"),
        "side": _text(row.get("side"), "UNKNOWN"),
        "entry": _text(row.get("entry_price")),
        "stop_loss": _text(row.get("stop_loss")),
        "take_profit": _text(row.get("take_profit")),
        "size": _text(row.get("volume")),
        "last_price": _text(row.get("last_price")),
        "status": _text(row.get("status"), "OPEN"),
        "timeframe": _text(row.get("timeframe")),
        "entry_time": _text(row.get("entry_time")),
    }


def _symbol_row(symbol: str) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "evaluations": 0,
        "setups": 0,
        "no_setup": 0,
        "decisions": _empty_decisions(),
        "trades": 0,
        "open": 0,
        "closed": 0,
        "wins": 0,
        "losses": 0,
        "net_pnl": 0.0,
        "win_rate": None,
    }


def load_evidence_data(db: Optional[str | Path] = None) -> dict[str, Any]:
    """Load the evidence ledger into a dashboard payload.

    The database path comes from the explicit argument, then the
    ``AEIGIS_EVIDENCE_DB`` environment variable, then ``data/evidence.db``.
    """
    path = resolve_evidence_db_path(db)
    payload = _empty_payload()
    if not path.exists():
        payload["message"] = f"Evidence database not found: {path}."
        return payload
    try:
        conn = _connect_readonly(path)
    except sqlite3.Error as exc:
        payload["message"] = f"Could not open evidence database: {exc}."
        return payload

    try:
        has_evals = _table_exists(conn, "evals")
        has_trades = _table_exists(conn, "paper_trades")
        if not has_evals and not has_trades:
            payload["message"] = "Evidence database has no evaluations yet."
            payload["source_db"] = path.name
            return payload

        eval_rows = (
            _rows(
                conn,
                "SELECT as_of, symbol, timeframe, bias, decision, reason, "
                "setup_found FROM evals",
            )
            if has_evals
            else []
        )
        recent_rows = (
            _rows(
                conn,
                "SELECT as_of, symbol, timeframe, bias, decision, reason, "
                "setup_found FROM evals ORDER BY as_of DESC, id DESC "
                f"LIMIT {RECENT_EVALUATION_LIMIT}",
            )
            if has_evals
            else []
        )
        trade_rows = (
            _rows(
                conn,
                "SELECT symbol, side, status, entry_price, stop_loss, "
                "take_profit, volume, last_price, entry_time, timeframe, "
                "net_pnl FROM paper_trades ORDER BY entry_time, id",
            )
            if has_trades
            else []
        )
        first_evaluation = None
        last_evaluation = None
        last_trade_update = None
        if has_evals:
            first = conn.execute("SELECT MIN(as_of) AS v FROM evals").fetchone()
            last = conn.execute("SELECT MAX(as_of) AS v FROM evals").fetchone()
            first_evaluation = first["v"] if first else None
            last_evaluation = last["v"] if last else None
        if has_trades:
            updated = conn.execute(
                "SELECT MAX(updated_at) AS v FROM paper_trades"
            ).fetchone()
            last_trade_update = updated["v"] if updated else None
    except sqlite3.Error as exc:
        payload["message"] = f"Could not read evidence database: {exc}."
        return payload
    finally:
        conn.close()

    decisions = _empty_decisions()
    setups = 0
    for row in eval_rows:
        bucket = _decision_bucket(row.get("decision"), row.get("reason"))
        decisions[bucket] = decisions.get(bucket, 0) + 1
        if _int(row.get("setup_found")) == 1:
            setups += 1
    evaluations = len(eval_rows)

    symbols: dict[str, dict[str, Any]] = {}
    for row in eval_rows:
        symbol = _text(row.get("symbol"), "UNKNOWN")
        entry = symbols.setdefault(symbol, _symbol_row(symbol))
        entry["evaluations"] += 1
        if _int(row.get("setup_found")) == 1:
            entry["setups"] += 1
        else:
            entry["no_setup"] += 1
        bucket = _decision_bucket(row.get("decision"), row.get("reason"))
        entry["decisions"][bucket] = entry["decisions"].get(bucket, 0) + 1

    open_rows: list[dict[str, Any]] = []
    closed_count = 0
    wins = 0
    losses = 0
    breakeven = 0
    net_pnl = 0.0
    for row in trade_rows:
        symbol = _text(row.get("symbol"), "UNKNOWN")
        entry = symbols.setdefault(symbol, _symbol_row(symbol))
        status = _text(row.get("status")).upper()
        entry["trades"] += 1
        if status == "OPEN":
            entry["open"] += 1
            open_rows.append(row)
            continue
        if status != "CLOSED":
            continue
        closed_count += 1
        entry["closed"] += 1
        value = _num(row.get("net_pnl")) or 0.0
        net_pnl += value
        entry["net_pnl"] += value
        if value > 0:
            wins += 1
            entry["wins"] += 1
        elif value < 0:
            losses += 1
            entry["losses"] += 1
        else:
            breakeven += 1

    for entry in symbols.values():
        closed = entry["closed"]
        entry["win_rate"] = (
            entry["wins"] / closed if closed else None
        )

    payload.update(
        {
            "available": True,
            "source_db": path.name,
            "totals": {
                "evaluations": evaluations,
                "setups": setups,
                "no_setup": evaluations - setups,
                "decisions": decisions,
            },
            "paper_trades": {
                "total": len(trade_rows),
                "open": len(open_rows),
                "closed": closed_count,
            },
            "performance": {
                "net_pnl": net_pnl,
                "win_rate": wins / closed_count if closed_count else None,
                "wins": wins,
                "losses": losses,
                "breakeven": breakeven,
                "closed": closed_count,
            },
            "recent_evaluations": [
                _recent_evaluation(row) for row in recent_rows
            ],
            "open_trades": [_open_trade(row) for row in open_rows],
            "by_symbol": [
                symbols[symbol] for symbol in sorted(symbols)
            ],
            "first_evaluation": first_evaluation,
            "last_evaluation": last_evaluation,
            "last_trade_update": last_trade_update,
        }
    )
    return payload
