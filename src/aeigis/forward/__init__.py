"""Forward testing / paper trading (Phase 7).

PAPER mode only: the deterministic engine consumes a closed-candle sequence,
runs the production SMC -> proposal -> risk pipeline, simulates fills with the
same execution model as the Phase 5 backtester, records every evaluation,
signal, decision, trade, miss and equity point to SQLite, and reports
performance, forward-vs-backtest divergence and market-behaviour drift. No
real orders are ever placed.
"""
from aeigis.forward.behavior import (
    BehaviorChangeReport,
    BehaviorConfig,
    BehaviorWindow,
    detect_behavior_change,
)
from aeigis.forward.comparison import (
    ComparisonMetrics,
    ComparisonTolerance,
    ForwardBacktestComparison,
    compare_forward_to_backtest,
)
from aeigis.forward.engine import (
    ENGINE_VERSION,
    ForwardSymbol,
    PaperEngine,
    run_paper_session,
)
from aeigis.forward.live import (
    AdapterNotConfigured,
    LiveCycleResult,
    LiveDataConfig,
    LivePaperRunner,
    LiveSessionResult,
    build_adapter,
    fetch_dataset,
    fetch_symbol_data,
    run_live_paper_cycle,
    run_live_paper_session,
)
from aeigis.forward.models import (
    DecisionRecord,
    EvaluationRecord,
    ForwardResult,
    MissedRecord,
    PerformanceSnapshot,
    SignalRecord,
)
from aeigis.forward.store import ForwardLog

__all__ = [
    "AdapterNotConfigured",
    "BehaviorChangeReport",
    "BehaviorConfig",
    "BehaviorWindow",
    "ComparisonMetrics",
    "ComparisonTolerance",
    "DecisionRecord",
    "ENGINE_VERSION",
    "EvaluationRecord",
    "ForwardBacktestComparison",
    "ForwardLog",
    "ForwardResult",
    "ForwardSymbol",
    "LiveCycleResult",
    "LiveDataConfig",
    "LivePaperRunner",
    "LiveSessionResult",
    "MissedRecord",
    "PaperEngine",
    "PerformanceSnapshot",
    "SignalRecord",
    "build_adapter",
    "compare_forward_to_backtest",
    "detect_behavior_change",
    "fetch_dataset",
    "fetch_symbol_data",
    "run_live_paper_cycle",
    "run_live_paper_session",
    "run_paper_session",
]
