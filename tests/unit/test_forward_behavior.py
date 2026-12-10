"""Deterministic market-behaviour drift detection (Phase 7)."""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from aeigis.forward import BehaviorConfig, detect_behavior_change
from tests.unit.backtest_fixtures import make_closed_trade

START = make_closed_trade().entry_time


def _trade(index: int, net_pnl: str):
    return make_closed_trade(
        net_pnl=net_pnl,
        entry_time=START + timedelta(hours=index),
        exit_time=START + timedelta(hours=index, minutes=5),
    )


class _Signal:
    def __init__(self, index: int, bias: str) -> None:
        self.as_of = START + timedelta(hours=index)
        self.signal_id = f"S-{index}"
        self.bias = bias


def test_insufficient_trades_do_not_report_drift() -> None:
    report = detect_behavior_change([_trade(i, "100") for i in range(4)])
    assert report.drift_detected is False
    assert report.regime_shift is False
    assert report.windows == ()
    assert any("insufficient closed trades" in reason for reason in report.reasons)


def test_stable_performance_reports_no_drift() -> None:
    report = detect_behavior_change([_trade(i, "100") for i in range(10)])
    assert len(report.windows) == 2
    assert [window.win_rate for window in report.windows] == [1.0, 1.0]
    assert report.deltas == {"win_rate": 0.0, "avg_r": 0.0}
    assert report.drift_detected is False
    assert report.regime_shift is False


def test_performance_drift_is_detected_from_windows() -> None:
    trades = [_trade(i, "100") for i in range(5)]
    trades += [_trade(i, "-100") for i in range(5, 10)]
    report = detect_behavior_change(trades)

    assert len(report.windows) == 2
    assert report.windows[0].win_rate == 1.0
    assert report.windows[1].win_rate == 0.0
    assert report.deltas["win_rate"] == -1.0
    assert report.deltas["avg_r"] == -4.0
    assert report.drift_detected is True
    assert report.regime_shift is True
    assert any("win rate drifted" in reason for reason in report.reasons)
    assert any("average R drifted" in reason for reason in report.reasons)


def test_signal_bias_shift_is_detected() -> None:
    signals = [_Signal(i, "BULLISH" if i < 4 else "BEARISH") for i in range(8)]
    report = detect_behavior_change([], signals=signals)

    assert report.windows == ()
    assert report.signal_bias["first_half_bullish"] == 1.0
    assert report.signal_bias["second_half_bullish"] == 0.0
    assert report.signal_bias["bullish_shift"] == -1.0
    assert report.drift_detected is True
    assert report.regime_shift is True
    assert any("signal bias mix shifted" in reason for reason in report.reasons)


def test_stable_signal_bias_and_short_series_report_nothing() -> None:
    stable = [_Signal(i, "BULLISH") for i in range(8)]
    report = detect_behavior_change([], signals=stable)
    assert report.signal_bias["bullish_shift"] == 0.0
    assert report.drift_detected is False
    assert not any("shifted" in reason for reason in report.reasons)

    too_short = [_Signal(i, "BULLISH") for i in range(3)]
    short = detect_behavior_change([], signals=too_short)
    assert short.signal_bias == {}
    assert short.drift_detected is False


def test_plain_string_bias_sequence_is_supported() -> None:
    report = detect_behavior_change(
        [], signals=("BULLISH",) * 4 + ("BEARISH",) * 4
    )
    assert report.signal_bias["bullish_shift"] == -1.0
    assert report.drift_detected is True


def test_missing_r_values_yield_no_drift_delta() -> None:
    trades = [
        replace(_trade(i, "100"), r_multiple=None) for i in range(10)
    ]
    report = detect_behavior_change(trades)
    assert len(report.windows) == 2
    assert report.deltas["avg_r"] is None
    assert report.drift_detected is False


def test_invalid_window_configuration_is_rejected() -> None:
    with pytest.raises(ValueError):
        detect_behavior_change([], config=BehaviorConfig(window_trades=0))
