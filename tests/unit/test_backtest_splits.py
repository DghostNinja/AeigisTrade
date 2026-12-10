from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest

from aeigis.backtest import (
    BacktestConfig,
    BacktestResult,
    chronological_split,
    parameter_sensitivity,
    walk_forward_windows,
)
from aeigis.backtest import splits as splits_module
from aeigis.backtest.splits import (
    DatasetSplit,
    Period,
    apply_parameter_overrides,
)
from tests.unit.backtest_fixtures import (
    ENTRY_CLOSE,
    bare_m5_dataset,
    make_closed_trade,
)

UTC = timezone.utc


def test_chronological_split_boundaries_are_ordered_and_exclusive() -> None:
    dataset = bare_m5_dataset(20)
    times = dataset.decision_times()
    split = chronological_split(
        dataset, train_fraction=0.5, validation_fraction=0.25
    )
    assert split.train.start == times[0]
    assert split.train.end == times[9]
    assert split.validation.start == times[10]
    assert split.validation.end == times[14]
    assert split.test.start == times[15]
    assert split.test.end == times[19]
    assert split.train.end < split.validation.start
    assert split.validation.end < split.test.start


def test_split_requires_enough_data() -> None:
    with pytest.raises(ValueError):
        chronological_split(bare_m5_dataset(2))


def test_walk_forward_windows_advance_without_overlap() -> None:
    dataset = bare_m5_dataset(20)
    times = dataset.decision_times()
    windows = walk_forward_windows(
        dataset, train_size=8, validation_size=4, test_size=4, step=4
    )
    assert len(windows) == 2
    first, second = windows
    assert first.train.start == times[0]
    assert first.train.end == times[7]
    assert first.validation.start == times[8]
    assert first.validation.end == times[11]
    assert first.test.start == times[12]
    assert first.test.end == times[15]
    assert second.train.start == times[4]
    assert second.test.end == times[19]
    assert first.test.end < second.test.start


def test_walk_forward_rejects_zero_sizes() -> None:
    dataset = bare_m5_dataset(20)
    with pytest.raises(ValueError):
        walk_forward_windows(
            dataset, train_size=0, validation_size=4, test_size=4
        )


def test_apply_parameter_overrides_changes_hash_and_values() -> None:
    config = BacktestConfig()
    updated = apply_parameter_overrides(
        config, {"smc.swing_lookback": 3, "execution.reward_multiple": "3"}
    )
    assert updated.smc.swing_lookback == 3
    assert updated.execution.reward_multiple == Decimal("3")
    assert updated.config_hash != config.config_hash


def test_parameter_overrides_require_a_known_prefix() -> None:
    with pytest.raises(ValueError):
        apply_parameter_overrides(BacktestConfig(), {"swing_lookback": 3})


def _fake_result(value: int) -> BacktestResult:
    trade = make_closed_trade(
        net_pnl=str(value * 100),
        risk_amount="50",
        equity_at_entry="1000",
        entry_time=ENTRY_CLOSE,
        exit_time=ENTRY_CLOSE,
        exit_reason="TP",
    )
    return BacktestResult(
        initial_balance=Decimal("1000"),
        final_balance=Decimal("1000") + trade.net_pnl,
        final_equity=Decimal("1000") + trade.net_pnl,
        config_hash=f"hash-{value}",
        dataset_ref="fake",
        data_start=ENTRY_CLOSE,
        data_end=ENTRY_CLOSE,
        trades=(trade,),
        rejected=(),
        equity_curve=(),
        metadata={},
    )


def test_parameter_sensitivity_never_optimizes_on_test_set(monkeypatch) -> None:
    dataset = bare_m5_dataset(20)
    times = dataset.decision_times()
    split = DatasetSplit(
        train=Period(times[0], times[9]),
        validation=Period(times[10], times[14]),
        test=Period(times[15], times[19]),
    )
    calls: list[tuple[datetime, datetime, int]] = []

    def fake_run(slice_dataset, config):
        lookback = config.smc.swing_lookback
        calls.append(
            (
                slice_dataset.data_start,
                slice_dataset.data_end,
                lookback,
            )
        )
        return _fake_result(lookback)

    monkeypatch.setattr(splits_module, "run_backtest", fake_run)
    result = parameter_sensitivity(
        dataset,
        BacktestConfig(),
        {"smc.swing_lookback": [1, 2, 3]},
        split,
        optimize_on="train",
        score_metric="net_pnl",
    )
    assert result.best_params == {"smc.swing_lookback": 3}
    selected = [c for c in result.candidates if c.selected]
    assert len(selected) == 1 and selected[0].params == {"smc.swing_lookback": 3}
    # First three calls are the train-only candidate sweep.
    assert all(end == split.train.end for _, end, _ in calls[:3])
    assert all(lookback in (1, 2, 3) for _, _, lookback in calls[:3])
    # Validation and test are evaluated only after selection, once each.
    assert calls[3][1] == split.validation.end
    assert calls[4][1] == split.test.end
    assert calls[3][2] == calls[4][2] == 3


def test_parameter_sensitivity_can_select_on_validation() -> None:
    dataset = bare_m5_dataset(20)
    times = dataset.decision_times()
    split = DatasetSplit(
        train=Period(times[0], times[9]),
        validation=Period(times[10], times[14]),
        test=Period(times[15], times[19]),
    )
    result = parameter_sensitivity(
        dataset,
        BacktestConfig(),
        {"smc.swing_lookback": [1, 2]},
        split,
        optimize_on="validation",
        score_metric="net_pnl",
    )
    assert result.optimize_on == "validation"
    assert result.best_params in (
        {"smc.swing_lookback": 1},
        {"smc.swing_lookback": 2},
    )
