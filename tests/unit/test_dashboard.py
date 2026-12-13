"""Read only dashboard loading, aggregation and HTML generation tests."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import sys
from html.parser import HTMLParser
from pathlib import Path

import pytest

from aeigis.dashboard import (
    generate_dashboard,
    load_dashboard_data,
    render_dashboard,
    resolve_db_path,
)
from aeigis.forward.store import ForwardLog

SESSION_ID = "fixture-session"
SETUP_LONG = "SETUP:EUR/USD:M15:EUR/USD:M15:BOS:BULLISH:10:8:OB:EUR/USD:M15:BULLISH:10:9"
SETUP_SHORT = "SETUP:BTC/USD:M15:BTC/USD:M15:BOS:BEARISH:20:18:OB:BTC/USD:M15:BEARISH:20:19"


def _insert_trade(
    conn: sqlite3.Connection,
    *,
    trade_id: str,
    symbol: str,
    side: str,
    setup_id: str,
    session_tag: str,
    entry_time: str,
    status: str,
    net_pnl: str | None,
    r_multiple: float | None,
    volume: str = "1.0",
    entry: str = "1.1000",
    stop: str = "1.0900",
    target: str = "1.1200",
    exit_time: str | None = None,
    exit_reason: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO forward_paper_trades (
            session_id, trade_id, proposal_id, setup_id, symbol, venue, side,
            setup_timeframe, volume, entry_price, raw_entry_price, stop_loss,
            take_profit, entry_time, entry_commission, spread, slippage,
            equity_at_entry, session_tag, regime, status, exit_time, exit_price,
            raw_exit_price, exit_reason, gap_fill, exit_commission, gross_pnl,
            net_pnl, risk_amount, r_multiple, spread_slippage_cost
        ) VALUES (?, ?, ?, ?, ?, 'TEST', ?, 'M15', ?, ?, ?, ?, ?, ?, '0', '0',
                  '0', '10000', ?, 'TREND', ?, ?, ?, ?, ?, 0, '0', ?, ?, '25', ?, '0.1')
        """,
        (
            SESSION_ID,
            trade_id,
            f"proposal-{trade_id}",
            setup_id,
            symbol,
            side,
            volume,
            entry,
            entry,
            stop,
            target,
            entry_time,
            session_tag,
            status,
            exit_time,
            target if net_pnl is not None else None,
            target if net_pnl is not None else None,
            exit_reason,
            net_pnl,
            net_pnl,
            r_multiple,
        ),
    )


def _make_fixture(tmp_path: Path) -> tuple[Path, Path]:
    db = tmp_path / "journal.db"
    ForwardLog(str(db)).close()
    reports = tmp_path / "reports"
    reports.mkdir()
    with sqlite3.connect(db) as conn:
        conn.execute(
            """
            INSERT INTO forward_sessions (
                session_id, mode, symbols, initial_balance, smc_config_hash,
                risk_config_hash, backtest_config_hash, execution_config_json,
                engine_version, data_start, data_end, created_at, status
            ) VALUES (?, 'PAPER', 'EUR/USD,BTC/USD,ETH/USD', '10000', 'smc',
                      'risk', 'bt', '{}', 'engine', '2026-01-01T00:00:00+00:00',
                      '2026-01-03T00:00:00+00:00', '2026-01-03T00:00:00+00:00',
                      'COMPLETED')
            """,
            (SESSION_ID,),
        )
        _insert_trade(
            conn,
            trade_id="t1",
            symbol="EUR/USD",
            side="LONG",
            setup_id=SETUP_LONG,
            session_tag="LONDON",
            entry_time="2026-01-01T10:00:00+00:00",
            exit_time="2026-01-01T10:30:00+00:00",
            status="CLOSED",
            net_pnl="50",
            r_multiple=2.0,
            exit_reason="TP",
        )
        _insert_trade(
            conn,
            trade_id="t2",
            symbol="BTC/USD",
            side="SHORT",
            setup_id=SETUP_SHORT,
            session_tag="ASIA",
            entry_time="2026-01-01T11:00:00+00:00",
            exit_time="2026-01-01T11:30:00+00:00",
            status="CLOSED",
            net_pnl="-30",
            r_multiple=-1.0,
            exit_reason="SL",
        )
        _insert_trade(
            conn,
            trade_id="t3",
            symbol="EUR/USD",
            side="LONG",
            setup_id=SETUP_LONG,
            session_tag="LONDON",
            entry_time="2026-01-01T12:00:00+00:00",
            exit_time="2026-01-01T12:30:00+00:00",
            status="CLOSED",
            net_pnl="20",
            r_multiple=1.0,
            exit_reason="TP",
        )
        _insert_trade(
            conn,
            trade_id="t4",
            symbol="ETH/USD",
            side="LONG",
            setup_id="SETUP:ETH/USD:M15:ETH/USD:M15:BOS:BULLISH:30:28:OB:ETH/USD:M15:BULLISH:30:29",
            session_tag="ASIA",
            entry_time="2026-01-01T13:00:00+00:00",
            status="OPEN",
            net_pnl=None,
            r_multiple=None,
        )
        for index, (time, equity) in enumerate(
            [
                ("2026-01-01T09:00:00+00:00", "10000"),
                ("2026-01-01T10:30:00+00:00", "10050"),
                ("2026-01-01T11:30:00+00:00", "10020"),
                ("2026-01-01T12:30:00+00:00", "10040"),
            ]
        ):
            conn.execute(
                """
                INSERT INTO forward_equity (
                    session_id, as_of, balance, equity, open_positions,
                    realized_pnl, drawdown_pct
                ) VALUES (?, ?, ?, ?, 0, '0', 0)
                """,
                (SESSION_ID, time, equity, equity),
            )
        conn.execute(
            """
            INSERT INTO forward_decisions (
                session_id, decision_id, signal_id, as_of, symbol, side,
                proposal_id, approved, outcome, final_volume, monetary_risk,
                effective_rr, failed_checks_json, reasons_json, checks_json,
                total_cost, input_hash, config_hash
            ) VALUES (?, 'd1', 's1', '2026-01-02T09:00:00+00:00', 'BTC/USD',
                      'SHORT', 'p1', 0, 'REJECTED', '1.0', '50', '1.5',
                      '["risk_reward"]',
                      '["risk_reward: below minimum"]', '[]', '0', 'in', 'cf')
            """,
            (SESSION_ID,),
        )
        conn.execute(
            """
            INSERT INTO forward_missed (
                session_id, dedupe_key, as_of, symbol, setup_id, proposal_id,
                decision_id, side, entry_price, stop_loss, take_profit,
                reason_code, detail
            ) VALUES (?, 'k1', '2026-01-02T09:00:00+00:00', 'BTC/USD', ?,
                      'p1', 'd1', 'SHORT', '1.1000', '1.1100', '1.0800',
                      'REJECTED_BY_RISK', 'Risk reward below minimum')
            """,
            (SESSION_ID, SETUP_SHORT),
        )
    report = {
        "title": "Fixture report",
        "generated_at": "2026-01-03T00:00:00+00:00",
        "classification": "PAPER / read-only / fixture",
        "disclaimer": "Fixture data only.",
        "session": {"session_id": SESSION_ID, "symbols": ["EUR/USD", "BTC/USD", "ETH/USD"]},
        "data_validation": {
            "total_candles": 230,
            "volume_zero_candles": 35,
            "candle_validation_failures": 1,
            "volume_note": "Fixture volume note.",
        },
        "history": {
            "EUR/USD": {
                "timeframes": {
                    "H4": {"gaps": 2, "volume_zero": 10, "count": 100},
                    "M15": {"gaps": 1, "volume_zero": 5, "count": 50},
                }
            },
            "BTC/USD": {
                "timeframes": {
                    "M5": {"gaps": 0, "volume_zero": 20, "count": 80},
                }
            },
        },
    }
    (reports / "fixture.json").write_text(json.dumps(report), encoding="utf-8")
    older = dict(report)
    older["session"] = {"session_id": "other-session", "symbols": []}
    older["generated_at"] = "2025-01-03T00:00:00+00:00"
    older["data_validation"] = {"total_candles": 1, "volume_zero_candles": 1}
    (reports / "older.json").write_text(json.dumps(older), encoding="utf-8")
    return db, reports


def test_loader_aggregates_kpis_breakdowns_and_quality(tmp_path) -> None:
    db, reports = _make_fixture(tmp_path)
    data = load_dashboard_data(db, reports_dir=reports)
    assert data["meta"]["session_id"] == SESSION_ID
    assert data["meta"]["symbols"] == ["EUR/USD", "BTC/USD", "ETH/USD"]
    kpis = data["kpis"]
    assert kpis["net_pnl"] == pytest.approx(40.0)
    assert kpis["trades"] == 3
    assert kpis["wins"] == 2
    assert kpis["losses"] == 1
    assert kpis["open_trades"] == 1
    assert kpis["win_rate"] == pytest.approx(2 / 3)
    assert kpis["profit_factor"] == pytest.approx(70 / 30)
    assert kpis["avg_r"] == pytest.approx(2 / 3)
    assert kpis["max_drawdown"] == pytest.approx(30.0)
    assert kpis["max_drawdown_pct"] == pytest.approx(30 / 10050 * 100)

    assert len(data["trades"]) == 4
    assert data["trades"][0]["symbol"] == "ETH/USD"
    assert data["trades"][0]["outcome"] == "OPEN"

    symbols = data["breakdowns"]["symbol"]
    eur = next(row for row in symbols if row["key"] == "EUR/USD")
    assert eur["trades"] == 2
    assert eur["win_rate"] == pytest.approx(1.0)
    assert eur["avg_r"] == pytest.approx(1.5)
    sessions = data["breakdowns"]["session"]
    london = next(row for row in sessions if row["key"] == "LONDON")
    assert london["trades"] == 2
    assert any("BOS BULLISH" in row["label"] for row in data["breakdowns"]["setup"])

    assert len(data["rejected"]) == 1
    assert "below minimum" in data["rejected"][0]["reason"]
    assert data["rejected"][0]["checks"] == ["risk_reward"]
    assert len(data["missed"]) == 1
    assert data["missed"][0]["reason_code"] == "REJECTED_BY_RISK"

    quality = data["quality"]
    assert quality["gaps"] == 3
    assert quality["zero_volume"] == 35
    assert quality["total_candles"] == 230
    assert quality["validation_failures"] == 1
    assert quality["zero_volume_pct"] == pytest.approx(35 / 230 * 100)


def test_loader_selects_report_for_journal_session(tmp_path) -> None:
    db, reports = _make_fixture(tmp_path)
    data = load_dashboard_data(db, reports_dir=reports)
    assert data["quality"]["total_candles"] == 230


def test_generate_dashboard_writes_valid_self_contained_html(tmp_path) -> None:
    db, reports = _make_fixture(tmp_path)
    data = load_dashboard_data(db, reports_dir=reports)
    out = tmp_path / "dashboard.html"
    path = generate_dashboard(data, out)
    text = path.read_text(encoding="utf-8")
    assert text.startswith("<!doctype html>")
    assert 'id="dashboard-data"' in text
    assert 'id="chartjs-vendored"' in text
    assert "cdn.jsdelivr.net" not in text
    assert "fallbackEquity" in text
    assert "fallbackBars" in text
    assert "\u2013" not in text
    assert "\u2014" not in text
    assert "\u2012" not in text
    assert "\u2015" not in text
    assert "\u2212" not in text

    match = re.search(
        r'<script id="dashboard-data" type="application/json">(.*?)</script>',
        text,
        re.S,
    )
    assert match is not None
    embedded = json.loads(match.group(1).replace("<\\/", "</"))
    assert embedded["kpis"]["trades"] == 3
    assert embedded["meta"]["session_id"] == SESSION_ID

    parser = HTMLParser()
    parser.feed(text)
    parser.close()


def test_render_dashboard_is_deterministic_for_same_payload(tmp_path) -> None:
    db, reports = _make_fixture(tmp_path)
    data = load_dashboard_data(db, reports_dir=reports)
    assert render_dashboard(data) == render_dashboard(data)


def test_render_dashboard_chart_polish_markers(tmp_path) -> None:
    db, reports = _make_fixture(tmp_path)
    data = load_dashboard_data(db, reports_dir=reports)
    html = render_dashboard(data)
    for marker in (
        "defaultVisibleBars",
        "displaySymbol",
        "function plural(",
        "chartEmptyHtml",
        "labelVisible",
        "Session ",
        "@media (max-width: 420px)",
    ):
        assert marker in html
    for char in ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212"):
        assert char not in html


def test_missing_database_raises(tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        resolve_db_path(tmp_path / "missing.db")


def test_env_db_path_is_used_when_default_is_absent(tmp_path, monkeypatch) -> None:
    db, _ = _make_fixture(tmp_path)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AEIGIS_DB_PATH", str(db))
    assert resolve_db_path() == db


def test_dashboard_imports_without_a_display() -> None:
    env = os.environ.copy()
    env.pop("DISPLAY", None)
    env.pop("WAYLAND_DISPLAY", None)
    completed = subprocess.run(
        [sys.executable, "-c", "import aeigis.dashboard; print('ok')"],
        capture_output=True,
        text=True,
        env=env,
        cwd=Path(__file__).resolve().parents[2],
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "ok"
