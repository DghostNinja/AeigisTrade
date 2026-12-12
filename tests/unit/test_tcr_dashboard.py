"""Dashboard TCR panel loading, rendering and endpoint tests (no port binding)."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path

from aeigis.dashboard.data import (
    build_tcr_panel,
    load_newest_tcr_report,
)
from aeigis.dashboard.render import render_dashboard
from aeigis.dashboard.server import DashboardServer
from tests.unit.test_dashboard import _make_fixture

UTC = timezone.utc
DASH_CHARS = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")


def _tcr_report() -> dict:
    return {
        "report_type": "tcr_backtest",
        "generated_at": "2026-12-12T10:00:00+00:00",
        "symbols": ["frxEURGBP", "cryBTCUSD"],
        "days": 30,
        "period_start": "2026-11-12T00:00:00+00:00",
        "period_end": "2026-12-12T00:00:00+00:00",
        "initial_balance": "10000",
        "final_balance": "10150",
        "config_hash": "abc123",
        "metrics": {
            "total_trades": 3,
            "wins": 2,
            "losses": 1,
            "breakeven": 0,
            "win_rate": 0.6667,
            "profit_factor": 1.8,
            "avg_r": 0.42,
            "net_pnl": "150",
            "max_drawdown": "60",
            "max_drawdown_pct": 0.6,
        },
        "by_symbol": {
            "frxEURGBP": {
                "total_trades": 2,
                "wins": 1,
                "losses": 1,
                "win_rate": 0.5,
                "profit_factor": 1.2,
                "avg_r": 0.1,
                "net_pnl": "50",
                "max_drawdown": "40",
            },
            "cryBTCUSD": {
                "total_trades": 1,
                "wins": 1,
                "losses": 0,
                "win_rate": 1.0,
                "profit_factor": None,
                "avg_r": 1.1,
                "net_pnl": "100",
                "max_drawdown": "0",
            },
        },
        "trades": [
            {
                "entry_time": "2026-12-01T10:00:00+00:00",
                "exit_time": "2026-12-01T12:00:00+00:00",
                "symbol": "frxEURGBP",
                "side": "LONG",
                "entry_price": "0.8500",
                "exit_price": "0.8550",
                "exit_reason": "TP",
                "net_pnl": "100",
                "r_multiple": 3.0,
            },
            {
                "entry_time": "2026-12-02T10:00:00+00:00",
                "exit_time": "2026-12-02T11:00:00+00:00",
                "symbol": "frxEURGBP",
                "side": "SHORT",
                "entry_price": "0.8550",
                "exit_price": "0.8560",
                "exit_reason": "SL",
                "net_pnl": "-50",
                "r_multiple": -1.0,
            },
            {
                "entry_time": "2026-12-03T10:00:00+00:00",
                "exit_time": "2026-12-03T14:00:00+00:00",
                "symbol": "cryBTCUSD",
                "side": "LONG",
                "entry_price": "50000",
                "exit_price": "50500",
                "exit_reason": "TP",
                "net_pnl": "100",
                "r_multiple": 3.0,
            },
        ],
        "rejected": 2,
    }


def test_load_newest_tcr_report_picks_latest_file(tmp_path: Path) -> None:
    reports = tmp_path
    older = dict(_tcr_report(), generated_at="2026-12-11T10:00:00+00:00")
    newer = dict(_tcr_report(), generated_at="2026-12-12T10:00:00+00:00")
    (reports / "tcr_backtest_20261211T100000Z.json").write_text(
        json.dumps(older), encoding="utf-8"
    )
    (reports / "tcr_backtest_20261212T100000Z.json").write_text(
        json.dumps(newer), encoding="utf-8"
    )
    selected = load_newest_tcr_report(reports)
    assert selected is not None
    assert selected["report_file"] == "tcr_backtest_20261212T100000Z.json"
    assert selected["generated_at"] == "2026-12-12T10:00:00+00:00"


def test_build_tcr_panel_normalizes_report() -> None:
    panel = build_tcr_panel(_tcr_report())
    assert panel["available"] is True
    assert panel["kpis"]["trades"] == 3
    assert panel["kpis"]["net_pnl"] == 150.0
    assert panel["kpis"]["max_drawdown"] == 60.0
    assert panel["by_symbol"][0]["symbol"] == "cryBTCUSD"
    assert len(panel["trades"]) == 3
    assert panel["equity"][0]["equity"] == 10000.0
    assert panel["equity"][-1]["equity"] == 10150.0


def test_build_tcr_panel_empty_state() -> None:
    panel = build_tcr_panel(None)
    assert panel["available"] is False
    assert panel["message"]


def test_render_dashboard_contains_tcr_panel() -> None:
    panel = build_tcr_panel(_tcr_report())
    html = render_dashboard({"tcr": panel})
    for marker in (
        'id="tcr-backtest"',
        'id="tcrKpis"',
        'id="tcrSymbols"',
        'id="tcrEquityChart"',
        'id="tcrTrades"',
        "/api/tcr_backtest",
            "function renderTcr()",
    ):
        assert marker in html
    for char in DASH_CHARS:
        assert char not in html
    match = re.search(
        r'<script id="dashboard-data" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    assert match is not None
    payload = json.loads(match.group(1))
    assert payload["tcr"]["available"] is True


def test_render_dashboard_tcr_empty_state() -> None:
    html = render_dashboard({"tcr": build_tcr_panel(None)})
    assert "No TCR backtest report found" in html
    for char in DASH_CHARS:
        assert char not in html


def test_server_tcr_endpoint_without_binding_a_port(tmp_path: Path) -> None:
    db, reports = _make_fixture(tmp_path)
    (reports / "tcr_backtest_20261212T100000Z.json").write_text(
        json.dumps(_tcr_report()), encoding="utf-8"
    )
    server = DashboardServer(
        db,
        reports_dir=reports,
        fetch_charts=False,
        now=lambda: datetime(2026, 12, 12, 12, 0, tzinfo=UTC),
    )
    status, content_type, body = server.route("/api/tcr_backtest", {})
    assert status == 200
    assert content_type == "application/json; charset=utf-8"
    payload = json.loads(body)
    assert payload["available"] is True
    assert payload["kpis"]["trades"] == 3
    assert payload["live"]["generated_at"]
