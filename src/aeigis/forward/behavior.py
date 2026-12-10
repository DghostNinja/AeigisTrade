"""Deterministic market-behaviour drift detection for a paper session.

Two independent signals are combined:

* **Performance drift** — the realised win rate / average R of the most recent
  window of closed trades compared with the first window.
* **Signal-regime shift** — the H4 bias mix of confirmed signals in the second
  half of the session compared with the first half.

Only data already recorded by the paper engine is used; no clock or randomness.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from statistics import fmean
from typing import Optional, Sequence

from aeigis.backtest.models import ClosedTrade

ZERO = Decimal("0")


@dataclass(frozen=True)
class BehaviorConfig:
    window_trades: int = 5
    win_rate_drift: float = 0.20
    avg_r_drift: float = 0.50
    min_signals_per_half: int = 4
    signal_bias_shift: float = 0.40


@dataclass(frozen=True)
class BehaviorWindow:
    index: int
    trade_count: int
    win_rate: Optional[float]
    avg_r: Optional[float]
    net_pnl: Decimal


@dataclass(frozen=True)
class BehaviorChangeReport:
    drift_detected: bool
    regime_shift: bool
    reasons: tuple[str, ...]
    windows: tuple[BehaviorWindow, ...]
    deltas: dict[str, Optional[float]] = field(default_factory=dict)
    signal_bias: dict[str, Optional[float]] = field(default_factory=dict)


def _window(index: int, trades: Sequence[ClosedTrade]) -> BehaviorWindow:
    wins = sum(1 for trade in trades if trade.net_pnl > ZERO)
    r_values = [
        trade.r_multiple for trade in trades if trade.r_multiple is not None
    ]
    return BehaviorWindow(
        index=index,
        trade_count=len(trades),
        win_rate=(wins / len(trades)) if trades else None,
        avg_r=(fmean(r_values) if r_values else None),
        net_pnl=sum((trade.net_pnl for trade in trades), ZERO),
    )


def _bias(signal: object) -> Optional[str]:
    value = getattr(signal, "bias", None)
    if value is None:
        value = signal if isinstance(signal, str) else None
    if value is None:
        return None
    return str(getattr(value, "value", value))


def _bias_timeline(signals: Sequence[object]) -> list[tuple[object, Optional[str]]]:
    def key(signal: object):
        return (
            getattr(signal, "as_of", None) or getattr(signal, "created_at", None),
            getattr(signal, "signal_id", ""),
        )

    return [(signal, _bias(signal)) for signal in sorted(signals, key=key)]


def detect_behavior_change(
    trades: Sequence[ClosedTrade],
    *,
    signals: Sequence[object] = (),
    config: Optional[BehaviorConfig] = None,
) -> BehaviorChangeReport:
    cfg = config or BehaviorConfig()
    if cfg.window_trades <= 0:
        raise ValueError("window_trades must be > 0")

    ordered = tuple(
        sorted(trades, key=lambda trade: (trade.exit_time, trade.trade_id))
    )
    windows: list[BehaviorWindow] = []
    if len(ordered) >= 2 * cfg.window_trades:
        count = len(ordered) // cfg.window_trades
        for index in range(count):
            chunk = ordered[
                index * cfg.window_trades : (index + 1) * cfg.window_trades
            ]
            windows.append(_window(index, chunk))

    reasons: list[str] = []
    drift_reasons: list[str] = []
    deltas: dict[str, Optional[float]] = {}
    regime_shift = False

    if len(windows) < 2:
        reasons.append(
            "insufficient closed trades for a two-window performance comparison"
        )
    else:
        first, last = windows[0], windows[-1]
        deltas["win_rate"] = _delta(last.win_rate, first.win_rate)
        deltas["avg_r"] = _delta(last.avg_r, first.avg_r)
        if (
            deltas["win_rate"] is not None
            and abs(deltas["win_rate"]) >= cfg.win_rate_drift
        ):
            detail = (
                f"win rate drifted {deltas['win_rate']:+.4f} "
                f"({first.win_rate:.4f} -> {last.win_rate:.4f})"
            )
            reasons.append(detail)
            drift_reasons.append(detail)
            regime_shift = True
        if (
            deltas["avg_r"] is not None
            and abs(deltas["avg_r"]) >= cfg.avg_r_drift
        ):
            detail = (
                f"average R drifted {deltas['avg_r']:+.4f} "
                f"({first.avg_r:.4f} -> {last.avg_r:.4f})"
            )
            reasons.append(detail)
            drift_reasons.append(detail)
            regime_shift = True

    signal_bias: dict[str, Optional[float]] = {}
    timeline = _bias_timeline(signals)
    if len(timeline) >= 2 * cfg.min_signals_per_half:
        midpoint = len(timeline) // 2
        first_half = [bias for _, bias in timeline[:midpoint] if bias is not None]
        second_half = [bias for _, bias in timeline[midpoint:] if bias is not None]
        if first_half and second_half:
            first_bull = first_half.count("BULLISH") / len(first_half)
            second_bull = second_half.count("BULLISH") / len(second_half)
            signal_bias["first_half_bullish"] = first_bull
            signal_bias["second_half_bullish"] = second_bull
            shift = second_bull - first_bull
            signal_bias["bullish_shift"] = shift
            if abs(shift) >= cfg.signal_bias_shift:
                detail = (
                    f"signal bias mix shifted {shift:+.4f} "
                    f"({first_bull:.4f} -> {second_bull:.4f} bullish)"
                )
                reasons.append(detail)
                drift_reasons.append(detail)
                regime_shift = True

    return BehaviorChangeReport(
        drift_detected=bool(drift_reasons),
        regime_shift=regime_shift,
        reasons=tuple(reasons),
        windows=tuple(windows),
        deltas=deltas,
        signal_bias=signal_bias,
    )


def _delta(
    recent: Optional[float], baseline: Optional[float]
) -> Optional[float]:
    if recent is None or baseline is None:
        return None
    return recent - baseline
