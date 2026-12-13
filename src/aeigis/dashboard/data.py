"""Read only loading and aggregation for the forward journal dashboard.

This module uses only the Python standard library. It opens the SQLite journal in
read only mode, loads the newest report JSON from ``reports/`` when available and
turns both into one JSON safe payload for the HTML generator.
"""
from __future__ import annotations

import json
import os
import sqlite3
import urllib.parse
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from statistics import fmean
from typing import Any, Iterable, Optional

from aeigis.context.service import build_dashboard_context
from aeigis.dashboard.evidence import load_evidence_data

DEFAULT_DB = Path("data/paper3d.db")
DASH_CHARS = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")


def resolve_db_path(db: Optional[str | Path] = None) -> Path:
    """Resolve the journal path: explicit argument, local default, then env."""
    if db is not None:
        path = Path(db).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"journal database not found: {path}")
        return path
    if DEFAULT_DB.exists():
        return DEFAULT_DB
    env_path = os.environ.get("AEIGIS_DB_PATH")
    if env_path:
        path = Path(env_path).expanduser()
        if not path.exists():
            raise FileNotFoundError(f"journal database not found: {path}")
        return path
    raise FileNotFoundError(
        "no journal database found. Pass --db or set AEIGIS_DB_PATH."
    )


def _connect_readonly(path: Path) -> sqlite3.Connection:
    uri_path = urllib.parse.quote(path.resolve().as_posix(), safe="/:")
    conn = sqlite3.connect(f"file:{uri_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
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


def _json_list(value: object) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [_text(item) for item in value if _text(item)]
    try:
        parsed = json.loads(str(value))
    except (TypeError, ValueError, json.JSONDecodeError):
        return [_text(value)]
    if isinstance(parsed, list):
        return [_text(item) for item in parsed if _text(item)]
    return [_text(parsed)]


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _rows(
    conn: sqlite3.Connection,
    table: str,
    session_id: Optional[str],
    order: str,
) -> list[dict[str, Any]]:
    if not _table_exists(conn, table):
        return []
    if session_id is not None:
        cursor = conn.execute(
            f"SELECT * FROM {table} WHERE session_id = ? ORDER BY {order}",
            (session_id,),
        )
    else:
        cursor = conn.execute(f"SELECT * FROM {table} ORDER BY {order}")
    return [dict(row) for row in cursor.fetchall()]


def _load_journal(path: Path, session_id: Optional[str]) -> dict[str, Any]:
    conn = _connect_readonly(path)
    try:
        session: Optional[dict[str, Any]] = None
        chosen = session_id
        if _table_exists(conn, "forward_sessions"):
            if session_id is not None:
                row = conn.execute(
                    "SELECT * FROM forward_sessions WHERE session_id = ?",
                    (session_id,),
                ).fetchone()
            else:
                row = conn.execute(
                    """
                    SELECT * FROM forward_sessions
                    ORDER BY COALESCE(created_at, data_start, '') DESC, rowid DESC
                    LIMIT 1
                    """
                ).fetchone()
            if row is not None:
                session = dict(row)
                chosen = str(session["session_id"])
        return {
            "session": session,
            "trades": _rows(
                conn, "forward_paper_trades", chosen, "entry_time, trade_id"
            ),
            "equity": _rows(conn, "forward_equity", chosen, "as_of"),
            "decisions": _rows(
                conn, "forward_decisions", chosen, "as_of, decision_id"
            ),
            "missed": _rows(conn, "forward_missed", chosen, "as_of, symbol"),
        }
    finally:
        conn.close()


def load_reports(reports_dir: Optional[str | Path]) -> list[tuple[Path, dict[str, Any]]]:
    """Load JSON report files, skipping malformed files."""
    if reports_dir is None:
        return []
    directory = Path(reports_dir).expanduser()
    if not directory.exists() or not directory.is_dir():
        return []
    reports: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict):
            reports.append((path, payload))
    return reports


def select_report(
    reports: Iterable[tuple[Path, dict[str, Any]]],
    session_id: Optional[str],
) -> Optional[dict[str, Any]]:
    items = list(reports)
    if not items:
        return None
    matching = [
        item
        for item in items
        if isinstance(item[1].get("session"), dict)
        and item[1]["session"].get("session_id") == session_id
    ]
    candidates = matching or items

    def key(item: tuple[Path, dict[str, Any]]) -> str:
        return str(item[1].get("generated_at") or "")

    return max(candidates, key=key)[1]


def is_tcr_report(path: Path, payload: Optional[dict[str, Any]] = None) -> bool:
    """True for a TCR backtest report (never treated as a forward report)."""
    if path.name.startswith("tcr_backtest_"):
        return True
    return bool(payload) and payload.get("report_type") == "tcr_backtest"


def load_tcr_reports(
    reports_dir: Optional[str | Path],
) -> list[tuple[Path, dict[str, Any]]]:
    """Load ``tcr_backtest_*.json`` files, newest filename last."""
    if reports_dir is None:
        return []
    directory = Path(reports_dir).expanduser()
    if not directory.exists() or not directory.is_dir():
        return []
    reports: list[tuple[Path, dict[str, Any]]] = []
    for path in sorted(directory.glob("tcr_backtest_*.json")):
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if isinstance(payload, dict):
            reports.append((path, payload))
    return reports


def load_newest_tcr_report(
    reports_dir: Optional[str | Path],
) -> Optional[dict[str, Any]]:
    reports = load_tcr_reports(reports_dir)
    if not reports:
        return None
    path, payload = reports[-1]
    result = dict(payload)
    result.setdefault("report_file", path.name)
    return result


def build_tcr_panel(report: Optional[dict[str, Any]]) -> dict[str, Any]:
    """Normalise a TCR backtest report for the read only dashboard."""
    if not report:
        return {
            "available": False,
            "message": "No TCR backtest report found.",
        }
    metrics = report.get("metrics") if isinstance(report.get("metrics"), dict) else {}
    initial = _num(report.get("initial_balance")) or 0.0
    raw_trades = report.get("trades") if isinstance(report.get("trades"), list) else []
    trades = []
    for trade in raw_trades:
        if not isinstance(trade, dict):
            continue
        trades.append(
            {
                "entry_time": _text(trade.get("entry_time")),
                "exit_time": _text(trade.get("exit_time")),
                "symbol": _text(trade.get("symbol")),
                "side": _text(trade.get("side")),
                "entry_price": _text(trade.get("entry_price")),
                "exit_price": _text(trade.get("exit_price")),
                "exit_reason": _text(trade.get("exit_reason")),
                "net_pnl": _num(trade.get("net_pnl")),
                "r_multiple": _num(trade.get("r_multiple")),
            }
        )
    trades.sort(key=lambda row: (row["exit_time"] or "", row["entry_time"]))
    balance = initial
    equity = [
        {
            "time": _text(report.get("period_start")),
            "equity": balance,
        }
    ]
    for trade in trades:
        balance += trade["net_pnl"] or 0.0
        equity.append(
            {
                "time": trade["exit_time"] or trade["entry_time"],
                "equity": balance,
            }
        )
    by_symbol = []
    for symbol, row in sorted((report.get("by_symbol") or {}).items()):
        if not isinstance(row, dict):
            continue
        by_symbol.append(
            {
                "symbol": _text(symbol),
                "trades": _int(row.get("total_trades")),
                "wins": _int(row.get("wins")),
                "losses": _int(row.get("losses")),
                "win_rate": _num(row.get("win_rate")),
                "profit_factor": _num(row.get("profit_factor")),
                "avg_r": _num(row.get("avg_r")),
                "net_pnl": _num(row.get("net_pnl")),
                "max_drawdown": _num(row.get("max_drawdown")),
            }
        )
    return {
        "available": True,
        "report_file": _text(report.get("report_file")),
        "generated_at": _text(report.get("generated_at")),
        "period_start": _text(report.get("period_start")),
        "period_end": _text(report.get("period_end")),
        "days": _int(report.get("days")),
        "symbols": [_text(value) for value in report.get("symbols") or []],
        "config_hash": _text(report.get("config_hash")),
        "kpis": {
            "trades": _int(metrics.get("total_trades")),
            "wins": _int(metrics.get("wins")),
            "losses": _int(metrics.get("losses")),
            "win_rate": _num(metrics.get("win_rate")),
            "profit_factor": _num(metrics.get("profit_factor")),
            "avg_r": _num(metrics.get("avg_r")),
            "net_pnl": _num(metrics.get("net_pnl")),
            "max_drawdown": _num(metrics.get("max_drawdown")),
            "max_drawdown_pct": _num(metrics.get("max_drawdown_pct")),
            "initial_balance": initial,
        },
        "by_symbol": by_symbol,
        "equity": equity,
        "trades": trades,
        "rejected": _int(report.get("rejected")),
    }


def _closed_trades(trades: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    closed = []
    for trade in trades:
        if str(trade.get("status") or "").upper() != "CLOSED":
            continue
        if _num(trade.get("net_pnl")) is None:
            continue
        closed.append(trade)
    return closed


def _drawdown(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    peak = values[0]
    max_amount = 0.0
    max_pct = 0.0
    for value in values:
        if value > peak:
            peak = value
        amount = peak - value
        if amount > max_amount:
            max_amount = amount
        if peak > 0:
            pct = amount / peak * 100.0
            if pct > max_pct:
                max_pct = pct
    return max_amount, max_pct


def _equity_values(
    equity: Iterable[dict[str, Any]], closed: list[dict[str, Any]], initial: float
) -> list[float]:
    values = [_num(point.get("equity")) for point in equity]
    clean = [value for value in values if value is not None]
    if clean:
        return clean
    value = initial
    result = [value]
    for trade in sorted(closed, key=lambda row: str(row.get("exit_time") or "")):
        value += _num(trade.get("net_pnl")) or 0.0
        result.append(value)
    return result


def _infer_initial_balance(
    session: Optional[dict[str, Any]], equity: Iterable[dict[str, Any]]
) -> float:
    if session is not None:
        value = _num(session.get("initial_balance"))
        if value is not None:
            return value
    for point in equity:
        value = _num(point.get("balance"))
        if value is not None:
            return value
    return 0.0


def _basic_stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    wins = sum(1 for trade in items if (_num(trade.get("net_pnl")) or 0.0) > 0)
    losses = sum(1 for trade in items if (_num(trade.get("net_pnl")) or 0.0) < 0)
    r_values = [_num(trade.get("r_multiple")) for trade in items]
    r_values = [value for value in r_values if value is not None]
    return {
        "trades": len(items),
        "wins": wins,
        "losses": losses,
        "win_rate": (wins / len(items)) if items else None,
        "avg_r": float(fmean(r_values)) if r_values else None,
        "net_pnl": sum((_num(trade.get("net_pnl")) or 0.0) for trade in items),
    }


def compute_metrics(
    session: Optional[dict[str, Any]],
    trades: list[dict[str, Any]],
    equity: list[dict[str, Any]],
) -> dict[str, Any]:
    closed = _closed_trades(trades)
    stats = _basic_stats(closed)
    net_pnl = stats["net_pnl"]
    gross_profit = sum(
        value
        for value in (_num(trade.get("net_pnl")) for trade in closed)
        if value is not None and value > 0
    )
    gross_loss = -sum(
        value
        for value in (_num(trade.get("net_pnl")) for trade in closed)
        if value is not None and value < 0
    )
    initial = _infer_initial_balance(session, equity)
    max_dd_amount, max_dd_pct = _drawdown(
        _equity_values(equity, closed, initial)
    )
    open_trades = sum(
        1
        for trade in trades
        if str(trade.get("status") or "").upper() != "CLOSED"
    )
    return {
        "net_pnl": net_pnl,
        "win_rate": stats["win_rate"],
        "wins": stats["wins"],
        "losses": stats["losses"],
        "trades": stats["trades"],
        "open_trades": open_trades,
        "max_drawdown": max_dd_amount,
        "max_drawdown_pct": max_dd_pct,
        "profit_factor": (
            gross_profit / gross_loss if gross_loss > 0 else None
        ),
        "avg_r": stats["avg_r"],
        "initial_balance": initial,
    }


def _setup_label(value: object) -> str:
    text = _text(value, "UNSET")
    if text.startswith("BT:"):
        text = text[3:]
    parts = [part for part in text.split(":") if part]
    if len(parts) >= 8:
        timeframe = parts[2] if parts[0] == "SETUP" else ""
        event_index = next(
            (index for index, part in enumerate(parts) if part in ("BOS", "CHoCH")),
            None,
        )
        if event_index is not None:
            event = parts[event_index]
            direction = (
                parts[event_index + 1]
                if event_index + 1 < len(parts)
                else ""
            )
            numbers = [
                part
                for part in parts[event_index + 2 :]
                if part.isdigit()
            ][:2]
            label = " ".join(
                part for part in (timeframe, event, direction) if part
            )
            if numbers:
                label = f"{label} {'/'.join(numbers)}".strip()
            if label:
                return label
    if len(text) > 44:
        return f"{text[:41]}..."
    return text


def _breakdown(
    closed: list[dict[str, Any]], key_fn, label_fn
) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for trade in closed:
        groups[str(key_fn(trade) or "UNKNOWN")].append(trade)
    result = []
    for key, items in groups.items():
        stats = _basic_stats(items)
        result.append(
            {
                "key": _text(key),
                "label": _text(label_fn(key)),
                **stats,
            }
        )
    result.sort(key=lambda row: (-row["trades"], row["label"].lower()))
    return result


def compute_breakdowns(closed: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    return {
        "symbol": _breakdown(
            closed,
            lambda trade: _text(trade.get("symbol"), "UNKNOWN"),
            lambda key: key,
        ),
        "session": _breakdown(
            closed,
            lambda trade: _text(trade.get("session_tag"), "UNKNOWN"),
            lambda key: key.title(),
        ),
        "setup": _breakdown(
            closed,
            lambda trade: _text(trade.get("setup_id"), "UNSET"),
            _setup_label,
        ),
    }


def _trade_timeframe(trade: dict[str, Any]) -> str:
    raw = _text(trade.get("setup_timeframe")).upper()
    if raw in {"H4", "M15", "M5"}:
        return raw
    label = _setup_label(trade.get("setup_id"))
    for timeframe in ("H4", "M15", "M5"):
        if timeframe in label:
            return timeframe
    return "M15"


def _normalize_trade(trade: dict[str, Any]) -> dict[str, Any]:
    status = _text(trade.get("status"), "UNKNOWN").upper()
    net_pnl = _num(trade.get("net_pnl"))
    if status != "CLOSED" or net_pnl is None:
        outcome = "OPEN"
    elif net_pnl > 0:
        outcome = "WIN"
    elif net_pnl < 0:
        outcome = "LOSS"
    else:
        outcome = "FLAT"
    return {
        "symbol": _text(trade.get("symbol"), "UNKNOWN"),
        "side": _text(trade.get("side"), "UNKNOWN"),
        "entry": _text(trade.get("entry_price"), "n/a"),
        "stop": _text(trade.get("stop_loss"), "n/a"),
        "target": _text(trade.get("take_profit"), "n/a"),
        "size": _text(trade.get("volume"), "n/a"),
        "r": _num(trade.get("r_multiple")),
        "outcome": outcome,
        "exit_reason": _text(trade.get("exit_reason")),
        "pnl": net_pnl,
        "time": _text(trade.get("entry_time")),
        "exit_time": _text(trade.get("exit_time")),
        "session": _text(trade.get("session_tag")),
        "setup": _setup_label(trade.get("setup_id")),
        "timeframe": _trade_timeframe(trade),
        "status": status,
    }


def _normalize_rejected(decision: dict[str, Any]) -> dict[str, Any]:
    reasons = _json_list(decision.get("reasons_json"))
    failed = _json_list(decision.get("failed_checks_json"))
    summary = "; ".join(reasons) or "; ".join(failed)
    return {
        "time": _text(decision.get("as_of")),
        "symbol": _text(decision.get("symbol"), "UNKNOWN"),
        "side": _text(decision.get("side"), "UNKNOWN"),
        "outcome": _text(decision.get("outcome"), "REJECTED"),
        "reason": summary or "Rejected by risk",
        "checks": failed,
        "setup": _setup_label(decision.get("proposal_id")),
    }


def _normalize_missed(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "time": _text(row.get("as_of")),
        "symbol": _text(row.get("symbol"), "UNKNOWN"),
        "side": _text(row.get("side"), "UNKNOWN"),
        "reason_code": _text(row.get("reason_code"), "MISSED"),
        "detail": _text(row.get("detail"), "No detail recorded"),
        "entry": _text(row.get("entry_price"), "n/a"),
        "stop": _text(row.get("stop_loss"), "n/a"),
        "target": _text(row.get("take_profit"), "n/a"),
        "setup": _setup_label(row.get("setup_id")),
    }


def _quality(report: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if report is None:
        return None
    validation = report.get("data_validation") or {}
    history = report.get("history") or {}
    gaps = 0
    zero_volume = 0
    candles = 0
    by_symbol: list[dict[str, Any]] = []
    for symbol, info in sorted(history.items()):
        if not isinstance(info, dict):
            continue
        symbol_gaps = 0
        symbol_zero = 0
        symbol_candles = 0
        timeframes = info.get("timeframes") or {}
        for timeframe in timeframes.values():
            if not isinstance(timeframe, dict):
                continue
            symbol_gaps += _int(timeframe.get("gaps"))
            symbol_zero += _int(timeframe.get("volume_zero"))
            symbol_candles += _int(timeframe.get("count"))
        gaps += symbol_gaps
        zero_volume += symbol_zero
        candles += symbol_candles
        by_symbol.append(
            {
                "symbol": _text(symbol),
                "gaps": symbol_gaps,
                "zero_volume": symbol_zero,
                "candles": symbol_candles,
            }
        )
    total_candles = _int(validation.get("total_candles")) or candles
    zero_total = (
        _int(validation.get("volume_zero_candles"))
        if validation.get("volume_zero_candles") is not None
        else zero_volume
    )
    failures = _int(validation.get("candle_validation_failures"))
    return {
        "gaps": gaps,
        "zero_volume": zero_total,
        "total_candles": total_candles,
        "validation_failures": failures,
        "zero_volume_pct": (
            zero_total / total_candles * 100.0 if total_candles else None
        ),
        "by_symbol": by_symbol,
        "note": _text(validation.get("volume_note")),
    }


def _symbols(
    session: Optional[dict[str, Any]], report: Optional[dict[str, Any]]
) -> list[str]:
    if session is not None:
        raw = session.get("symbols")
        if isinstance(raw, str):
            values = [part.strip() for part in raw.split(",") if part.strip()]
            if values:
                return values
    if report is not None:
        raw = (report.get("session") or {}).get("symbols")
        if isinstance(raw, list):
            return [_text(value) for value in raw if _text(value)]
    return []


def _clean_payload(value: Any) -> Any:
    if isinstance(value, str):
        return _clean_text(value)
    if isinstance(value, list):
        return [_clean_payload(item) for item in value]
    if isinstance(value, dict):
        return {key: _clean_payload(item) for key, item in value.items()}
    return value


def load_dashboard_data(
    db: Optional[str | Path] = None,
    *,
    reports_dir: Optional[str | Path] = "reports",
    session_id: Optional[str] = None,
    context_db: Optional[str | Path] = None,
    evidence_db: Optional[str | Path] = None,
    news_currencies: Optional[Iterable[str]] = None,
    heatmap_vs: str = "usd",
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Load one journal session, the newest report and the market context."""
    path = resolve_db_path(db)
    journal = _load_journal(path, session_id)
    session = journal["session"]
    chosen_session_id = (
        str(session["session_id"])
        if session is not None
        else (session_id or None)
    )
    report = select_report(
        (
            item
            for item in load_reports(reports_dir)
            if not is_tcr_report(item[0], item[1])
        ),
        chosen_session_id,
    )
    trades = journal["trades"]
    equity = journal["equity"]
    closed = _closed_trades(trades)
    metrics = compute_metrics(session, trades, equity)
    normalized_trades = [
        _normalize_trade(trade)
        for trade in sorted(
            trades,
            key=lambda row: (
                str(row.get("entry_time") or ""),
                str(row.get("trade_id") or ""),
            ),
            reverse=True,
        )
    ]
    rejected = [
        _normalize_rejected(decision)
        for decision in sorted(
            (
                row
                for row in journal["decisions"]
                if str(row.get("outcome") or "").upper() == "REJECTED"
                or _int(row.get("approved")) == 0
            ),
            key=lambda row: str(row.get("as_of") or ""),
            reverse=True,
        )
    ]
    missed = [
        _normalize_missed(row)
        for row in sorted(
            journal["missed"],
            key=lambda row: str(row.get("as_of") or ""),
            reverse=True,
        )
    ]
    equity_points = [
        {
            "time": _text(point.get("as_of")),
            "equity": _num(point.get("equity")),
            "balance": _num(point.get("balance")),
            "drawdown_pct": _num(point.get("drawdown_pct")),
        }
        for point in equity
        if _num(point.get("equity")) is not None
    ]
    meta = {
        "title": _text((report or {}).get("title"), "Aeigis forward journal"),
        "session_id": chosen_session_id or "UNKNOWN",
        "mode": _text((session or {}).get("mode"), "PAPER"),
        "status": _text((session or {}).get("status"), "UNKNOWN"),
        "symbols": _symbols(session, report),
        "data_start": _text((session or {}).get("data_start")),
        "data_end": _text((session or {}).get("data_end")),
        "report_generated_at": _text((report or {}).get("generated_at")),
        "classification": _text((report or {}).get("classification")),
        "disclaimer": _text((report or {}).get("disclaimer")),
        "source_db": path.name,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    context = build_dashboard_context(
        context_db if context_db is not None else path,
        currencies=news_currencies,
        vs_currency=heatmap_vs,
        now=now,
    )
    payload = {
        "meta": meta,
        "kpis": metrics,
        "equity": equity_points,
        "trades": normalized_trades,
        "breakdowns": compute_breakdowns(closed),
        "rejected": rejected,
        "missed": missed,
        "quality": _quality(report),
        "context": context,
        "tcr": build_tcr_panel(load_newest_tcr_report(reports_dir)),
        "evidence": load_evidence_data(evidence_db),
    }
    return _clean_payload(payload)
