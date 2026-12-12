"""Continuous forward PAPER evidence accumulator (Phase 9).

This package runs the *existing* production SMC -> proposal -> risk -> paper
fill pipeline on live Deriv market data over a watchlist, records every
evaluation and every paper trade in SQLite, and reports a running track record.

It never places an order and never constructs a broker adapter. The Deriv
adapter is only asked for market data (specs, closed candles and tickers).
"""
from aeigis.evidence.models import Evaluation, SymbolResult
from aeigis.evidence.recorder import (
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_WATCHLIST,
    EvidenceRecorder,
)
from aeigis.evidence.report import build_report, format_report
from aeigis.evidence.store import EvidenceStore

__all__ = [
    "DEFAULT_INTERVAL_SECONDS",
    "DEFAULT_WATCHLIST",
    "Evaluation",
    "EvidenceRecorder",
    "EvidenceStore",
    "SymbolResult",
    "build_report",
    "format_report",
]
