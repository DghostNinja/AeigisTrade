"""Security tests: the MCP layer cannot bypass or self-approve risk."""
from __future__ import annotations

import asyncio

import pytest

from aeigis.mcp.server import TOOL_NAMES, create_server
from aeigis.mcp.tools import ToolPolicyError
from tests.unit.backtest_fixtures import WIN_ROWS, signal_dataset
from tests.unit.mcp_fixtures import (
    FakeAdapter,
    dataset_payload,
    make_tools,
    risk_payload,
    smc_payload,
)

_FORBIDDEN = {
    "approved",
    "approve",
    "approval",
    "force",
    "override",
    "bypass",
    "kill_switch",
    "risk_config",
    "limits",
    "final_volume",
    "risk_per_trade_pct",
    "max_daily_loss_pct",
    "max_weekly_loss_pct",
    "max_concurrent_positions",
    "min_rr",
}


def _listed_tools(tools):
    server = create_server(tools)
    return asyncio.run(server.list_tools())


def test_only_engine_tools_are_exposed() -> None:
    tools = make_tools(FakeAdapter())
    listed = _listed_tools(tools)

    assert sorted(tool.name for tool in listed) == sorted(TOOL_NAMES)
    for tool in listed:
        lowered = tool.name.lower()
        for word in ("approve", "execute", "order", "close", "journal", "live"):
            assert word not in lowered
    # No hidden approval/execution capability under any name.
    assert set(TOOL_NAMES) == {
        "market_data_get",
        "smc_analyze",
        "risk_evaluate",
        "backtest_run",
    }


def test_risk_tool_schema_exposes_no_risk_ownership_fields() -> None:
    listed = _listed_tools(make_tools(FakeAdapter()))
    risk_tool = next(tool for tool in listed if tool.name == "risk_evaluate")
    properties = risk_tool.input_schema["$defs"]["RiskEvaluateInput"]["properties"]

    assert set(properties).isdisjoint(_FORBIDDEN)


@pytest.mark.parametrize(
    "forbidden_key",
    [
        "approved",
        "force",
        "override",
        "bypass",
        "kill_switch",
        "risk_config",
        "risk_per_trade_pct",
        "max_daily_loss_pct",
    ],
)
def test_risk_evaluate_rejects_approval_and_override_fields(
    forbidden_key: str,
) -> None:
    tools = make_tools(FakeAdapter())

    with pytest.raises(ValueError):
        tools.risk_evaluate(risk_payload(**{forbidden_key: True}))


def test_rejected_verdict_cannot_be_overridden() -> None:
    tools = make_tools(FakeAdapter())

    rejected = tools.risk_evaluate(risk_payload(stop_loss=None))
    assert rejected["approved"] is False
    assert rejected["outcome"] == "REJECTED"

    # There is no parameter that turns a REJECTED verdict into an approval.
    for key in ("approved", "force", "override", "bypass"):
        with pytest.raises(ValueError):
            tools.risk_evaluate(risk_payload(stop_loss=None, **{key: True}))


def test_server_kill_switch_cannot_be_disarmed_via_mcp() -> None:
    tools = make_tools(FakeAdapter(), kill_switch=True)

    # Even a structurally valid proposal is rejected by the server-owned switch.
    rejected = tools.risk_evaluate(risk_payload())
    assert rejected["approved"] is False
    assert "kill_switch" in {check["check_id"] for check in rejected["failed_checks"]}

    # And a caller cannot smuggle in kill_switch=False to bypass it.
    with pytest.raises(ToolPolicyError):
        tools.risk_evaluate(risk_payload(kill_switch=False))


def test_backtest_cannot_lower_risk_limits() -> None:
    tools = make_tools(FakeAdapter())
    dataset = dataset_payload(signal_dataset(m5_rows=WIN_ROWS))

    with pytest.raises(ToolPolicyError):
        tools.backtest_run(
            {
                "dataset": dataset,
                "config": {"risk": {"max_daily_loss_pct": "100"}},
            }
        )
    with pytest.raises(ToolPolicyError):
        tools.backtest_run(
            {
                "dataset": dataset,
                "config": {"risk": {"risk_per_trade_pct": "50"}},
            }
        )


def test_read_only_tools_never_return_an_approval_field() -> None:
    tools = make_tools(FakeAdapter())
    smc = tools.smc_analyze(smc_payload())

    assert "approved" not in smc
    assert "approval" not in smc
    assert "final_volume" not in smc
