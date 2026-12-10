"""Forward-vs-backtest expectation comparison (Phase 7).

The forward engine and the backtester share the exact same production pipeline
and execution helpers. Comparing the two over the same data period, config and
symbol set therefore validates that the paper path has not diverged from the
historical expectations (trade count, win rate, average R, net P&L).
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.backtest.metrics import compute_metrics
from aeigis.backtest.models import BacktestResult, ClosedTrade
from aeigis.forward.models import ForwardResult

ZERO = Decimal("0")


@dataclass(frozen=True)
class ComparisonTolerance:
    trade_count: int = 0
    win_rate: float = 0.05
    avg_r: float = 0.10
    net_pnl: Decimal = Decimal("0.01")


@dataclass(frozen=True)
class ComparisonMetrics:
    trade_count: int
    win_rate: Optional[float]
    avg_r: Optional[float]
    expectancy: Optional[Decimal]
    net_pnl: Decimal


@dataclass(frozen=True)
class ForwardBacktestComparison:
    expected: ComparisonMetrics
    realized: ComparisonMetrics
    trade_count_divergence: int
    win_rate_divergence: Optional[float]
    avg_r_divergence: Optional[float]
    net_pnl_divergence: Decimal
    diverged: bool
    reasons: tuple[str, ...]
    config_hash_match: bool
    data_period_match: bool


def _metrics(trades: Sequence[ClosedTrade]) -> ComparisonMetrics:
    stats = compute_metrics(trades)
    return ComparisonMetrics(
        trade_count=stats.total_trades,
        win_rate=stats.win_rate,
        avg_r=stats.avg_r,
        expectancy=stats.expectancy,
        net_pnl=stats.net_pnl,
    )


def _delta(realized: Optional[float], expected: Optional[float]) -> Optional[float]:
    if realized is None or expected is None:
        return None
    return realized - expected


def compare_forward_to_backtest(
    forward: ForwardResult,
    backtest: BacktestResult,
    *,
    tolerance: Optional[ComparisonTolerance] = None,
) -> ForwardBacktestComparison:
    tol = tolerance or ComparisonTolerance()
    expected = _metrics(backtest.trades)
    realized = _metrics(forward.trades)

    trade_count_divergence = realized.trade_count - expected.trade_count
    win_rate_divergence = _delta(realized.win_rate, expected.win_rate)
    avg_r_divergence = _delta(realized.avg_r, expected.avg_r)
    net_pnl_divergence = realized.net_pnl - expected.net_pnl

    config_hash_match = forward.config_hash == backtest.config_hash
    data_period_match = (
        forward.data_start == backtest.data_start
        and forward.data_end == backtest.data_end
    )

    reasons: list[str] = []
    if abs(trade_count_divergence) > tol.trade_count:
        reasons.append(
            f"trade count realized {realized.trade_count} vs expected "
            f"{expected.trade_count} (delta {trade_count_divergence})"
        )
    if win_rate_divergence is not None and abs(win_rate_divergence) > tol.win_rate:
        reasons.append(
            f"win rate realized {realized.win_rate:.4f} vs expected "
            f"{expected.win_rate:.4f} (delta {win_rate_divergence:+.4f})"
        )
    if avg_r_divergence is not None and abs(avg_r_divergence) > tol.avg_r:
        reasons.append(
            f"avg R realized {realized.avg_r:.4f} vs expected "
            f"{expected.avg_r:.4f} (delta {avg_r_divergence:+.4f})"
        )
    if abs(net_pnl_divergence) > tol.net_pnl:
        reasons.append(
            f"net P&L realized {realized.net_pnl} vs expected "
            f"{expected.net_pnl} (delta {net_pnl_divergence})"
        )
    if not config_hash_match:
        reasons.append(
            "forward and backtest used different configuration hashes"
        )
    if not data_period_match:
        reasons.append("forward and backtest cover different data periods")

    return ForwardBacktestComparison(
        expected=expected,
        realized=realized,
        trade_count_divergence=trade_count_divergence,
        win_rate_divergence=win_rate_divergence,
        avg_r_divergence=avg_r_divergence,
        net_pnl_divergence=net_pnl_divergence,
        diverged=bool(reasons),
        reasons=tuple(reasons),
        config_hash_match=config_hash_match,
        data_period_match=data_period_match,
    )
