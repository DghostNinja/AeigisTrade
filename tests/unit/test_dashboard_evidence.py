"""Evidence ledger loader, endpoint and empty database handling tests."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pytest

from aeigis.dashboard import load_dashboard_data, render_dashboard
from aeigis.dashboard.evidence import (
    load_evidence_data,
    resolve_evidence_db_path,
)
from aeigis.dashboard.server import DashboardServer
from aeigis.evidence.store import EvidenceStore
from tests.unit.test_dashboard import _make_fixture

UTC = timezone.utc
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
DASH_CHARS = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")


def _insert_eval(
    conn: sqlite3.Connection,
    *,
    as_of: str,
    symbol: str,
    timeframe: str,
    bias: str | None,
    setup_found: int,
    decision: str,
    reason: str,
) -> None:
    conn.execute(
        """
        INSERT INTO evals (
            as_of, symbol, timeframe, bias, trend, setup_found, setup_id,
            decision, reason, created_at
        ) VALUES (?, ?, ?, ?, 'UP', ?, NULL, ?, ?, ?)
        """,
        (
            as_of,
            symbol,
            timeframe,
            bias,
            setup_found,
            decision,
            reason,
            as_of,
        ),
    )


def _insert_trade(
    conn: sqlite3.Connection,
    *,
    trade_id: str,
    symbol: str,
    side: str,
    status: str,
    entry_time: str,
    entry: str,
    stop: str,
    target: str,
    volume: str,
    last_price: str,
    net_pnl: str | None,
    r_multiple: float | None,
    exit_time: str | None,
    exit_reason: str | None,
) -> None:
    conn.execute(
        """
        INSERT INTO paper_trades (
            trade_id, symbol, timeframe, setup_id, proposal_id, venue, side,
            status, opened_at, entry_time, entry_price, raw_entry_price,
            stop_loss, take_profit, volume, risk_amount, equity_at_entry,
            spread, slippage, commission_per_lot, entry_commission, session,
            regime, spec_json, last_checked, last_price, exit_time, exit_price,
            raw_exit_price, exit_reason, gap_fill, exit_commission, gross_pnl,
            net_pnl, swap_cost, r_multiple, spread_slippage_cost, created_at,
            updated_at
        ) VALUES (?, ?, 'M15', ?, ?, 'DERIV', ?, ?, ?, ?, ?, ?, ?, ?, ?, '25',
                  '10000', '0', '0', '0', '0', 'LONDON', 'TREND', '{}', ?, ?,
                  ?, ?, ?, ?, 0, '0', ?, ?, '0', ?, '0', ?, ?)
        """,
        (
            trade_id,
            symbol,
            f"setup-{trade_id}",
            f"proposal-{trade_id}",
            side,
            status,
            entry_time,
            entry_time,
            entry,
            entry,
            stop,
            target,
            volume,
            entry_time,
            last_price,
            exit_time,
            entry if exit_time else None,
            entry if exit_time else None,
            exit_reason,
            net_pnl,
            net_pnl,
            r_multiple,
            entry_time,
            exit_time or entry_time,
        ),
    )


def _make_evidence_db(tmp_path: Path) -> Path:
    db = tmp_path / "evidence.db"
    EvidenceStore(str(db)).close()
    with sqlite3.connect(db) as conn:
        _insert_eval(
            conn,
            as_of="2026-12-01T10:00:00+00:00",
            symbol="EUR/USD",
            timeframe="M15",
            bias="BULLISH",
            setup_found=1,
            decision="TRADE",
            reason="risk approved; paper trade opened",
        )
        _insert_eval(
            conn,
            as_of="2026-12-01T10:15:00+00:00",
            symbol="EUR/USD",
            timeframe="M15",
            bias="BULLISH",
            setup_found=1,
            decision="NO_TRADE",
            reason="duplicate setup: already tracked",
        )
        _insert_eval(
            conn,
            as_of="2026-12-01T10:30:00+00:00",
            symbol="BTC/USD",
            timeframe="M15",
            bias=None,
            setup_found=0,
            decision="NO_TRADE",
            reason="market closed: weekend",
        )
        _insert_eval(
            conn,
            as_of="2026-12-01T10:45:00+00:00",
            symbol="BTC/USD",
            timeframe="M15",
            bias=None,
            setup_found=0,
            decision="NO_TRADE",
            reason="stale data: M15 candle is too old",
        )
        _insert_eval(
            conn,
            as_of="2026-12-01T11:00:00+00:00",
            symbol="ETH/USD",
            timeframe="M15",
            bias="BEARISH",
            setup_found=1,
            decision="REJECTED",
            reason="risk_reward: below minimum",
        )
        _insert_trade(
            conn,
            trade_id="e1",
            symbol="EUR/USD",
            side="LONG",
            status="CLOSED",
            entry_time="2026-12-01T10:00:00+00:00",
            entry="1.1000",
            stop="1.0900",
            target="1.1200",
            volume="0.50",
            last_price="1.1200",
            net_pnl="10",
            r_multiple=2.0,
            exit_time="2026-12-01T10:30:00+00:00",
            exit_reason="TP",
        )
        _insert_trade(
            conn,
            trade_id="e2",
            symbol="BTC/USD",
            side="SHORT",
            status="CLOSED",
            entry_time="2026-12-01T11:00:00+00:00",
            entry="60000",
            stop="60500",
            target="59000",
            volume="0.10",
            last_price="60500",
            net_pnl="-4",
            r_multiple=-1.0,
            exit_time="2026-12-01T11:30:00+00:00",
            exit_reason="SL",
        )
        _insert_trade(
            conn,
            trade_id="e3",
            symbol="ETH/USD",
            side="LONG",
            status="OPEN",
            entry_time="2026-12-01T12:00:00+00:00",
            entry="2500.00",
            stop="2450.00",
            target="2600.00",
            volume="1.00",
            last_price="2510.00",
            net_pnl=None,
            r_multiple=None,
            exit_time=None,
            exit_reason=None,
        )
    return db


def test_loader_aggregates_evidence_ledger(tmp_path: Path) -> None:
    db = _make_evidence_db(tmp_path)
    data = load_evidence_data(db)

    assert data["available"] is True
    assert data["source_db"] == "evidence.db"
    assert data["totals"]["evaluations"] == 5
    assert data["totals"]["setups"] == 3
    assert data["totals"]["no_setup"] == 2
    assert data["totals"]["decisions"] == {
        "TRADE": 1,
        "NO_TRADE": 1,
        "REJECTED": 1,
        "MARKET_CLOSED": 1,
        "STALE_DATA": 1,
    }
    assert data["paper_trades"] == {"total": 3, "open": 1, "closed": 2}
    assert data["performance"]["net_pnl"] == pytest.approx(6.0)
    assert data["performance"]["win_rate"] == pytest.approx(0.5)
    assert data["performance"]["wins"] == 1
    assert data["performance"]["losses"] == 1
    assert data["performance"]["closed"] == 2

    assert len(data["recent_evaluations"]) == 5
    newest = data["recent_evaluations"][0]
    assert newest["as_of"] == "2026-12-01T11:00:00+00:00"
    assert newest["symbol"] == "ETH/USD"
    assert newest["timeframe"] == "M15"
    assert newest["bias"] == "BEARISH"
    assert newest["decision"] == "REJECTED"
    assert "below minimum" in newest["reason"]

    assert len(data["open_trades"]) == 1
    trade = data["open_trades"][0]
    assert trade["symbol"] == "ETH/USD"
    assert trade["side"] == "LONG"
    assert trade["entry"] == "2500.00"
    assert trade["stop_loss"] == "2450.00"
    assert trade["take_profit"] == "2600.00"
    assert trade["size"] == "1.00"
    assert trade["last_price"] == "2510.00"
    assert trade["status"] == "OPEN"

    symbols = {row["symbol"]: row for row in data["by_symbol"]}
    assert symbols["EUR/USD"]["evaluations"] == 2
    assert symbols["EUR/USD"]["trades"] == 1
    assert symbols["EUR/USD"]["closed"] == 1
    assert symbols["EUR/USD"]["decisions"]["TRADE"] == 1
    assert symbols["BTC/USD"]["decisions"]["MARKET_CLOSED"] == 1
    assert symbols["BTC/USD"]["decisions"]["STALE_DATA"] == 1
    assert symbols["ETH/USD"]["open"] == 1
    assert symbols["ETH/USD"]["decisions"]["REJECTED"] == 1


def test_loader_handles_missing_and_empty_database(tmp_path: Path) -> None:
    missing = tmp_path / "missing.db"
    data = load_evidence_data(missing)
    assert data["available"] is False
    assert data["totals"]["evaluations"] == 0
    assert data["totals"]["decisions"]["TRADE"] == 0
    assert data["recent_evaluations"] == []
    assert data["open_trades"] == []
    assert data["by_symbol"] == []

    empty = tmp_path / "empty.db"
    sqlite3.connect(empty).close()
    data = load_evidence_data(empty)
    assert data["available"] is False
    assert data["totals"]["evaluations"] == 0
    assert data["paper_trades"]["open"] == 0
    assert data["performance"]["win_rate"] is None


def test_evidence_env_path_override(tmp_path: Path, monkeypatch) -> None:
    db = _make_evidence_db(tmp_path)
    monkeypatch.setenv("AEIGIS_EVIDENCE_DB", str(db))
    assert resolve_evidence_db_path() == db
    assert load_evidence_data()["available"] is True


def test_evidence_endpoint_and_page_panel(tmp_path: Path) -> None:
    journal, reports = _make_fixture(tmp_path)
    evidence_db = _make_evidence_db(tmp_path)
    server = DashboardServer(
        journal,
        reports_dir=reports,
        evidence_db=evidence_db,
        fetch_charts=False,
        now=lambda: NOW,
    )
    try:
        status, content_type, body = server.route("/api/evidence", {})
        assert status == 200
        assert content_type.startswith("application/json")
        payload = json.loads(body)
        assert payload["available"] is True
        assert payload["totals"]["evaluations"] == 5
        assert payload["totals"]["decisions"]["MARKET_CLOSED"] == 1
        assert payload["paper_trades"] == {"total": 3, "open": 1, "closed": 2}
        assert payload["performance"]["net_pnl"] == pytest.approx(6.0)
        assert len(payload["recent_evaluations"]) == 5
        assert len(payload["open_trades"]) == 1
        assert payload["by_symbol"]
        assert payload["live"]["generated_at"]

        html = server.render_page()
        for marker in (
            'id="evidence"',
            "renderEvidence",
            "Recent evidence decisions",
            "Open evidence paper trades",
            "Evidence by symbol",
            "/api/evidence",
        ):
            assert marker in html
        for char in DASH_CHARS:
            assert char not in html
    finally:
        server.shutdown()


def test_static_dashboard_embeds_evidence_payload(tmp_path: Path) -> None:
    journal, reports = _make_fixture(tmp_path)
    evidence_db = _make_evidence_db(tmp_path)
    data = load_dashboard_data(
        journal, reports_dir=reports, evidence_db=evidence_db
    )
    assert data["evidence"]["available"] is True
    assert data["evidence"]["totals"]["evaluations"] == 5
    html = render_dashboard(data)
    assert 'id="evidence"' in html
    for char in DASH_CHARS:
        assert char not in html
