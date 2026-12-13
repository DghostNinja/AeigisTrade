"""Historical backtesting engine (Phase 5).

Reuses the production SMC coordinator and risk engine; adds realistic fills,
account/equity simulation, walk-forward splits, metrics and reproducible
JSON/Markdown reports. No live execution and no UI.
"""
from aeigis.backtest.config import BacktestConfig, ExecutionConfig, StopMode, TieBreak
from aeigis.backtest.engine import ENGINE_VERSION, run_backtest
from aeigis.backtest.execution import (
    ExecutionModel,
    ExitResolution,
    floor_volume,
    price_value_per_lot,
)
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.backtest.metrics import (
    TradeStats,
    compute_baseline,
    compute_breakdowns,
    compute_metrics,
    stats_to_dict,
)
from aeigis.backtest.models import (
    BacktestResult,
    ClosedTrade,
    EquityPoint,
    Fill,
    OpenTrade,
    RejectedProposal,
)
from aeigis.backtest.proposals import TradeProposal, build_proposal
from aeigis.backtest.regime import RegimeTag, SessionTag, tag_regime, tag_session
from aeigis.backtest.report import (
    build_report,
    render_markdown,
    report_json,
    write_report,
)
from aeigis.backtest.splits import (
    DatasetSplit,
    Period,
    SensitivityCandidate,
    SensitivityResult,
    WalkForwardWindow,
    apply_parameter_overrides,
    chronological_split,
    parameter_sensitivity,
    walk_forward_windows,
)

__all__ = [
    "BacktestConfig",
    "BacktestResult",
    "ClosedTrade",
    "DatasetSplit",
    "ENGINE_VERSION",
    "EquityPoint",
    "ExecutionConfig",
    "ExecutionModel",
    "ExitResolution",
    "Fill",
    "MarketDataset",
    "OpenTrade",
    "Period",
    "RegimeTag",
    "RejectedProposal",
    "SensitivityCandidate",
    "SensitivityResult",
    "SessionTag",
    "SymbolData",
    "TieBreak",
    "StopMode",
    "TradeProposal",
    "TradeStats",
    "WalkForwardWindow",
    "apply_parameter_overrides",
    "build_proposal",
    "build_report",
    "chronological_split",
    "compute_baseline",
    "compute_breakdowns",
    "compute_metrics",
    "floor_volume",
    "parameter_sensitivity",
    "price_value_per_lot",
    "render_markdown",
    "report_json",
    "run_backtest",
    "stats_to_dict",
    "tag_regime",
    "tag_session",
    "walk_forward_windows",
    "write_report",
]
