"""Forward-vs-backtest divergence comparison (Phase 7)."""
from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

from aeigis.backtest.engine import run_backtest
from aeigis.forward import (
    ComparisonTolerance,
    compare_forward_to_backtest,
    run_paper_session,
)
from tests.unit.backtest_fixtures import (
    LOSS_ROWS,
    WIN_ROWS,
    signal_config,
    signal_dataset,
)


def _pair(forward_rows=WIN_ROWS, backtest_rows=WIN_ROWS, backtest_config=None):
    dataset = signal_dataset(m5_rows=forward_rows)
    forward = run_paper_session(dataset, signal_config(), session_id="cmp")
    backtest = run_backtest(
        signal_dataset(m5_rows=backtest_rows), backtest_config or signal_config()
    )
    return forward, backtest


def test_identical_data_and_config_show_no_divergence() -> None:
    forward, backtest = _pair()
    comparison = compare_forward_to_backtest(forward, backtest)

    assert comparison.config_hash_match is True
    assert comparison.data_period_match is True
    assert comparison.diverged is False
    assert comparison.reasons == ()
    assert comparison.expected == comparison.realized
    assert comparison.trade_count_divergence == 0
    assert comparison.win_rate_divergence == 0.0
    assert comparison.avg_r_divergence == 0.0
    assert comparison.net_pnl_divergence == Decimal("0.000")


def test_different_outcomes_are_flagged_beyond_tolerance() -> None:
    forward, backtest = _pair(forward_rows=WIN_ROWS, backtest_rows=LOSS_ROWS)
    comparison = compare_forward_to_backtest(forward, backtest)

    assert comparison.diverged is True
    assert comparison.expected.net_pnl == Decimal("-48.00")
    assert comparison.realized.net_pnl == Decimal("120.000")
    assert comparison.trade_count_divergence == 0
    assert comparison.win_rate_divergence == 1.0
    assert comparison.avg_r_divergence == 3.5
    assert comparison.net_pnl_divergence == Decimal("168.000")
    assert any("net P&L" in reason for reason in comparison.reasons)
    assert any("win rate" in reason for reason in comparison.reasons)


def test_tolerance_suppresses_small_divergence() -> None:
    forward, _ = _pair()
    divergent = replace(forward, trades=())
    strict = compare_forward_to_backtest(
        divergent,
        run_backtest(signal_dataset(m5_rows=WIN_ROWS), signal_config()),
        tolerance=ComparisonTolerance(
            trade_count=0,
            win_rate=0.0,
            avg_r=0.0,
            net_pnl=Decimal("0"),
        ),
    )
    assert strict.diverged is True
    assert strict.trade_count_divergence == -1

    loose = compare_forward_to_backtest(
        divergent,
        run_backtest(signal_dataset(m5_rows=WIN_ROWS), signal_config()),
        tolerance=ComparisonTolerance(
            trade_count=1,
            win_rate=1.0,
            avg_r=5.0,
            net_pnl=Decimal("1000"),
        ),
    )
    assert loose.diverged is False


def test_config_hash_mismatch_is_reported() -> None:
    forward, _ = _pair()
    backtest = run_backtest(
        signal_dataset(m5_rows=WIN_ROWS), signal_config(kill_switch=True)
    )
    comparison = compare_forward_to_backtest(forward, backtest)
    assert comparison.config_hash_match is False
    assert any("configuration hashes" in reason for reason in comparison.reasons)


def test_data_period_mismatch_is_reported() -> None:
    forward, backtest = _pair()
    shifted = replace(
        backtest, data_start=backtest.data_start + timedelta(minutes=5)
    )
    comparison = compare_forward_to_backtest(forward, shifted)
    assert comparison.data_period_match is False
    assert any("data periods" in reason for reason in comparison.reasons)
