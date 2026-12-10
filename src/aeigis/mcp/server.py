"""Runnable stdio MCP server exposing the Aeigis deterministic engines.

Start with::

    python -m aeigis.mcp

or the console script ``aeigis-mcp``. Registration snippet for OpenCode/Hermes
lives in ``INTEGRATION.md``.

The server is a thin transport wrapper: all computation happens in the
production engines via :class:`aeigis.mcp.tools.AeigisTools`. There is no tool
to approve, execute or override a trade.
"""
from __future__ import annotations

from typing import Any, Optional

from aeigis.mcp.schemas import (
    BacktestRunInput,
    MarketDataGetInput,
    RiskEvaluateInput,
    SmcAnalyzeInput,
)
from aeigis.mcp.tools import AeigisTools, build_default_tools

SERVER_NAME = "aeigis"

SERVER_INSTRUCTIONS = (
    "Aeigis deterministic trading engines. Tools return structured JSON from "
    "the production SMC, risk and backtest engines. risk_evaluate is the sole "
    "authority on trade approval; no tool can set risk limits, disarm the kill "
    "switch, approve a trade or override a REJECTED verdict. No live execution "
    "or journal tools are exposed in this phase."
)

TOOL_DESCRIPTIONS = {
    "market_data_get": (
        "Fetch closed candles from the configured venue adapter and return "
        "them as structured JSON with a freshness report. Read-only."
    ),
    "smc_analyze": (
        "Run the deterministic H4-bias / M15-setup / M5-confirmation SMC "
        "pipeline and return the full AnalysisBundle. Read-only."
    ),
    "risk_evaluate": (
        "Run the independent deterministic risk engine on a proposal. This is "
        "the sole approval authority; risk limits and the kill switch are "
        "server-owned and cannot be overridden."
    ),
    "backtest_run": (
        "Run the deterministic historical backtester on a dataset and return "
        "metrics plus a reproducible JSON/Markdown report. Strategy and risk "
        "configuration are pinned by the server."
    ),
}

TOOL_NAMES = ("market_data_get", "smc_analyze", "risk_evaluate", "backtest_run")


def create_server(tools: Optional[AeigisTools] = None) -> Any:
    """Create an MCP server bound to ``tools`` (lazy import of the SDK)."""
    from mcp.server.mcpserver import MCPServer

    service = tools or build_default_tools()
    server = MCPServer(
        name=SERVER_NAME,
        version=_engine_version(),
        instructions=SERVER_INSTRUCTIONS,
    )

    @server.tool(name="market_data_get", description=TOOL_DESCRIPTIONS["market_data_get"])
    def market_data_get(payload: MarketDataGetInput) -> dict[str, Any]:
        return service.market_data_get(payload.model_dump())

    @server.tool(name="smc_analyze", description=TOOL_DESCRIPTIONS["smc_analyze"])
    def smc_analyze(payload: SmcAnalyzeInput) -> dict[str, Any]:
        return service.smc_analyze(payload.model_dump())

    @server.tool(name="risk_evaluate", description=TOOL_DESCRIPTIONS["risk_evaluate"])
    def risk_evaluate(payload: RiskEvaluateInput) -> dict[str, Any]:
        return service.risk_evaluate(payload.model_dump())

    @server.tool(name="backtest_run", description=TOOL_DESCRIPTIONS["backtest_run"])
    def backtest_run(payload: BacktestRunInput) -> dict[str, Any]:
        return service.backtest_run(payload.model_dump())

    return server


def _engine_version() -> str:
    from aeigis import __version__

    return __version__


def main() -> None:
    """Run the server over stdio (blocking)."""
    create_server().run("stdio")


if __name__ == "__main__":  # pragma: no cover
    main()
