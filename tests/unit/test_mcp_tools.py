from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from aeigis.adapters.errors import DataUnavailableError
from aeigis.contracts.enums import Timeframe
from aeigis.mcp.tools import ToolPolicyError
from tests.unit.backtest_fixtures import LOSS_ROWS, WIN_ROWS, signal_dataset
from tests.unit.mcp_fixtures import (
    FakeAdapter,
    closed_m5,
    dataset_payload,
    forming_m5,
    make_tools,
    risk_payload,
    smc_payload,
)
from tests.unit.smc_fixtures import SYMBOL


def test_market_data_get_returns_closed_candles_and_freshness() -> None:
    adapter = FakeAdapter([*closed_m5(), forming_m5()])
    tools = make_tools(adapter)

    result = tools.market_data_get(
        {
            "venue": "OANDA",
            "symbol": SYMBOL,
            "timeframe": "M5",
            "count": 10,
        }
    )

    assert result["tool"] == "market_data_get"
    assert result["closed_only"] is True
    assert result["count"] == 4
    assert all(candle["is_closed"] for candle in result["candles"])
    assert result["freshness"]["status"] == "FRESH"
    assert result["freshness"]["is_stale"] is False
    # The adapter was asked for closed candles only; the forming bar is dropped.
    assert adapter.calls[0]["include_forming"] is False
    assert adapter.calls[0]["timeframe"] is Timeframe.M5


def test_market_data_get_fails_safely_when_adapter_has_no_data() -> None:
    tools = make_tools(FakeAdapter(error=DataUnavailableError("venue down")))

    with pytest.raises(DataUnavailableError):
        tools.market_data_get(
            {"venue": "OANDA", "symbol": SYMBOL, "timeframe": "M5"}
        )


def test_market_data_get_rejects_invalid_arguments() -> None:
    tools = make_tools(FakeAdapter(closed_m5()))

    with pytest.raises(ValidationError):
        tools.market_data_get(
            {"venue": "BINANCE", "symbol": SYMBOL, "timeframe": "M5"}
        )
    with pytest.raises(ValidationError):
        tools.market_data_get(
            {"venue": "OANDA", "symbol": SYMBOL, "timeframe": "M2"}
        )


def test_smc_analyze_runs_real_mtf_engine() -> None:
    tools = make_tools(FakeAdapter())
    payload = smc_payload()

    result = tools.smc_analyze(payload)

    assert result["tool"] == "smc_analyze"
    assert result["bias"] == "BULLISH"
    assert result["setup"] is not None and result["setup"]["valid"] is True
    assert result["confirmation"]["entry_confirmed"] is True
    assert result["conflicts"] == []
    assert result["bundle"]["strategy_version"] == "smc-phase3-v1"
    assert result["config_hash"] == tools.smc_config.config_hash
    assert result["engine_version"] == "aeigis-smc-1.0"


def test_smc_analyze_rejects_mismatched_timeframes() -> None:
    tools = make_tools(FakeAdapter())
    payload = smc_payload()
    payload["h4_candles"] = payload["m15_candles"]

    with pytest.raises(ValueError):
        tools.smc_analyze(payload)


def test_risk_evaluate_approves_valid_proposal() -> None:
    tools = make_tools(FakeAdapter())

    result = tools.risk_evaluate(risk_payload())

    assert result["tool"] == "risk_evaluate"
    assert result["authority"] == "aeigis.risk.engine"
    assert result["approved"] is True
    assert result["outcome"] == "APPROVED"
    assert Decimal(result["final_volume"]) > 0
    assert result["risk_config_hash"] == tools.risk_config.config_hash


def test_risk_evaluate_rejects_missing_stop_loss() -> None:
    tools = make_tools(FakeAdapter())

    result = tools.risk_evaluate(risk_payload(stop_loss=None))

    assert result["approved"] is False
    assert result["outcome"] == "REJECTED"
    assert result["final_volume"] is None
    assert "stop_loss_present" in {check["check_id"] for check in result["failed_checks"]}


def test_backtest_run_returns_metrics_and_report() -> None:
    tools = make_tools(FakeAdapter())
    payload = dataset_payload(signal_dataset(m5_rows=WIN_ROWS))

    result = tools.backtest_run({"dataset": payload})

    assert result["tool"] == "backtest_run"
    assert result["metrics"]["total_trades"] == 1
    assert Decimal(result["metrics"]["net_pnl"]) == Decimal("120")
    assert result["report"]["metadata"]["dataset_ref"] == "test:EUR/USD"
    assert result["report"]["metadata"]["code_version"] == "0.6.0"
    assert "Aeigis Backtest Report" in result["report_markdown"]


def test_backtest_run_accepts_account_and_execution_config_only() -> None:
    tools = make_tools(FakeAdapter())
    payload = dataset_payload(signal_dataset(m5_rows=LOSS_ROWS))

    result = tools.backtest_run(
        {
            "dataset": payload,
            "config": {
                "initial_balance": "5000",
                "execution": {"slippage_per_side": "0.0001"},
            },
        }
    )

    assert result["report"]["metadata"]["initial_balance"] == "5000"
    assert Decimal(result["metrics"]["net_pnl"]) < 0


def test_backtest_run_rejects_risk_and_strategy_overrides() -> None:
    tools = make_tools(FakeAdapter())
    payload = dataset_payload(signal_dataset(m5_rows=WIN_ROWS))

    with pytest.raises(ToolPolicyError):
        tools.backtest_run(
            {"dataset": payload, "config": {"risk": {"risk_per_trade_pct": "50"}}}
        )
    with pytest.raises(ToolPolicyError):
        tools.backtest_run({"dataset": payload, "config": {"smc": {}}})
    with pytest.raises(ToolPolicyError):
        tools.backtest_run(
            {"dataset": payload, "config": {"execution": {"reward_multiple": "10"}}}
        )
    with pytest.raises(ToolPolicyError):
        tools.backtest_run({"dataset": payload, "config": {"unknown": 1}})


def test_backtest_run_rejects_bad_dataset() -> None:
    tools = make_tools(FakeAdapter())

    with pytest.raises(ValueError):
        tools.backtest_run({"dataset": {"symbols": []}})


def test_default_adapter_factory_handles_venues_without_network() -> None:
    from aeigis.config.settings import Settings
    from aeigis.contracts.enums import Venue
    from aeigis.mcp.tools import build_default_adapter_factory

    factory = build_default_adapter_factory(Settings())

    with pytest.raises(ToolPolicyError):
        factory(Venue.OANDA)  # no credentials configured
    with pytest.raises(ToolPolicyError):
        factory(Venue.MT5)  # no MT5 adapter in this phase


def test_default_adapter_factory_builds_ccxt_when_installed() -> None:
    pytest.importorskip("ccxt")

    from aeigis.config.settings import Settings
    from aeigis.contracts.enums import Venue
    from aeigis.mcp.tools import build_default_adapter_factory

    factory = build_default_adapter_factory(Settings())
    adapter = factory(Venue.CCXT)
    assert adapter.venue is Venue.CCXT


def test_default_adapter_factory_ccxt_missing_raises_install_hint(monkeypatch) -> None:
    from aeigis.config.settings import Settings
    from aeigis.contracts.enums import Venue
    from aeigis.mcp.tools import build_default_adapter_factory

    monkeypatch.setattr("aeigis.adapters.ccxt.adapter.ccxt", None)
    factory = build_default_adapter_factory(Settings())
    with pytest.raises(ToolPolicyError, match=r"pip install -e \.\[ccxt\]"):
        factory(Venue.CCXT)


def test_default_tools_reads_server_kill_switch(monkeypatch) -> None:
    from aeigis.mcp.tools import build_default_tools

    monkeypatch.setenv("AEIGIS_KILL_SWITCH", "yes")
    tools = build_default_tools()
    assert tools.kill_switch is True

    monkeypatch.setenv("AEIGIS_KILL_SWITCH", "false")
    assert build_default_tools().kill_switch is False


def test_backtest_run_accepts_symbol_mapping_form() -> None:
    tools = make_tools(FakeAdapter())
    payload = dataset_payload(signal_dataset(m5_rows=WIN_ROWS))
    symbol = payload["symbols"][0]
    mapping = {symbol["symbol"]: {k: v for k, v in symbol.items() if k != "symbol"}}

    result = tools.backtest_run({"dataset": {"symbols": mapping}})

    assert result["metrics"]["total_trades"] == 1
    assert result["report"]["metadata"]["dataset_ref"] == "mcp"


def test_backtest_run_rejects_malformed_dataset_entries() -> None:
    tools = make_tools(FakeAdapter())

    with pytest.raises(ValueError):
        tools.backtest_run({"dataset": {"symbols": "not-a-list"}})
    with pytest.raises(ValueError):
        tools.backtest_run({"dataset": {"symbols": [{"venue": "OANDA"}]}})


def test_server_wrappers_delegate_to_the_same_tool_contract() -> None:
    import asyncio
    import json

    from aeigis.mcp.server import create_server

    tools = make_tools(FakeAdapter([*closed_m5(), forming_m5()]))
    server = create_server(tools)

    async def call(name: str, payload: dict) -> dict:
        result = await server.call_tool(name, {"payload": payload})
        return json.loads(result.content[0].text)

    async def run_all() -> tuple[dict, dict, dict, dict]:
        return (
            await call(
                "market_data_get",
                {"venue": "OANDA", "symbol": SYMBOL, "timeframe": "M5", "count": 10},
            ),
            await call("smc_analyze", smc_payload()),
            await call("risk_evaluate", risk_payload()),
            await call(
                "backtest_run",
                {"dataset": dataset_payload(signal_dataset(m5_rows=WIN_ROWS))},
            ),
        )

    market, smc, risk, backtest = asyncio.run(run_all())

    assert market["tool"] == "market_data_get" and market["count"] == 4
    assert smc["tool"] == "smc_analyze" and smc["bias"] == "BULLISH"
    assert risk["tool"] == "risk_evaluate" and risk["approved"] is True
    assert backtest["tool"] == "backtest_run"
    assert backtest["metrics"]["total_trades"] == 1
