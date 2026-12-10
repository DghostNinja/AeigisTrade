"""MCP integration layer (Phase 6).

Thin, callable wrappers over the deterministic SMC, risk and backtest engines.
The transport server lives in :mod:`aeigis.mcp.server` and is imported lazily so
the callable contract works without the optional MCP SDK.
"""
from __future__ import annotations

from aeigis.mcp.schemas import (
    BacktestRunInput,
    MarketDataGetInput,
    RiskEvaluateInput,
    SmcAnalyzeInput,
)
from aeigis.mcp.tools import (
    AeigisTools,
    ToolInputError,
    ToolPolicyError,
    build_default_adapter_factory,
    build_default_tools,
)

__all__ = [
    "AeigisTools",
    "BacktestRunInput",
    "MarketDataGetInput",
    "RiskEvaluateInput",
    "SmcAnalyzeInput",
    "ToolInputError",
    "ToolPolicyError",
    "build_default_adapter_factory",
    "build_default_tools",
]
