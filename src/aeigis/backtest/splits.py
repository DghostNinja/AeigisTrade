"""Chronological splits, walk-forward windows and parameter sensitivity.

The test period is never used to choose parameters. Selection is restricted to
the train period by default (validation is allowed, test is evaluation-only).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from itertools import product
from typing import Any, Mapping, Optional, Sequence

from aeigis.backtest.config import BacktestConfig, ExecutionConfig
from aeigis.backtest.engine import run_backtest
from aeigis.backtest.market import MarketDataset
from aeigis.backtest.metrics import TradeStats, compute_metrics
from aeigis.contracts.timestamps import ensure_utc
from aeigis.risk.config import RiskConfig
from aeigis.smc.config import SMCConfig


@dataclass(frozen=True)
class Period:
    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", ensure_utc(self.start))
        object.__setattr__(self, "end", ensure_utc(self.end))
        if self.end < self.start:
            raise ValueError("period end must not precede start")


@dataclass(frozen=True)
class DatasetSplit:
    train: Period
    validation: Period
    test: Period

    def __post_init__(self) -> None:
        if not (self.train.end < self.validation.start):
            raise ValueError("train and validation periods overlap")
        if not (self.validation.end < self.test.start):
            raise ValueError("validation and test periods overlap")

    def period(self, name: str) -> Period:
        if name == "train":
            return self.train
        if name == "validation":
            return self.validation
        if name == "test":
            return self.test
        raise ValueError(f"unknown split name {name!r}")


def chronological_split(
    dataset: MarketDataset,
    *,
    train_fraction: float = 0.6,
    validation_fraction: float = 0.2,
) -> DatasetSplit:
    if not (0.0 < train_fraction < 1.0):
        raise ValueError("train_fraction must be in (0, 1)")
    if not (0.0 < validation_fraction < 1.0):
        raise ValueError("validation_fraction must be in (0, 1)")
    if train_fraction + validation_fraction >= 1.0:
        raise ValueError("train + validation fractions must leave a test slice")

    times = dataset.decision_times()
    total = len(times)
    if total < 3:
        raise ValueError("need at least three decision timestamps for a split")

    n_train = int(total * train_fraction)
    n_validation = int(total * validation_fraction)
    n_train = max(1, n_train)
    n_validation = max(1, n_validation)
    n_test = total - n_train - n_validation
    if n_test < 1:
        n_train -= 1 - n_test
        n_test = 1
    if n_train < 1 or n_validation < 1:
        raise ValueError("dataset too small for the requested split")

    train_slice = times[:n_train]
    validation_slice = times[n_train : n_train + n_validation]
    test_slice = times[n_train + n_validation :]
    return DatasetSplit(
        train=Period(train_slice[0], train_slice[-1]),
        validation=Period(validation_slice[0], validation_slice[-1]),
        test=Period(test_slice[0], test_slice[-1]),
    )


@dataclass(frozen=True)
class WalkForwardWindow:
    index: int
    train: Period
    validation: Period
    test: Period
    train_start_index: int
    test_end_index: int


def walk_forward_windows(
    dataset: MarketDataset,
    *,
    train_size: int,
    validation_size: int,
    test_size: int,
    step: Optional[int] = None,
) -> tuple[WalkForwardWindow, ...]:
    if min(train_size, validation_size, test_size) <= 0:
        raise ValueError("walk-forward window sizes must be positive")
    stride = step if step is not None else test_size
    if stride <= 0:
        raise ValueError("walk-forward step must be positive")
    times = dataset.decision_times()
    span = train_size + validation_size + test_size
    windows: list[WalkForwardWindow] = []
    start = 0
    index = 0
    while start + span <= len(times):
        train_start = start
        train_end = train_start + train_size - 1
        validation_start = train_end + 1
        validation_end = validation_start + validation_size - 1
        test_start = validation_end + 1
        test_end = test_start + test_size - 1
        windows.append(
            WalkForwardWindow(
                index=index,
                train=Period(times[train_start], times[train_end]),
                validation=Period(times[validation_start], times[validation_end]),
                test=Period(times[test_start], times[test_end]),
                train_start_index=train_start,
                test_end_index=test_end,
            )
        )
        start += stride
        index += 1
    return tuple(windows)


def apply_parameter_overrides(
    config: BacktestConfig, overrides: Mapping[str, Any]
) -> BacktestConfig:
    """Apply ``smc.*`` / ``risk.*`` / ``execution.*`` overrides to a config."""
    smc_updates: dict[str, Any] = {}
    risk_updates: dict[str, Any] = {}
    execution_updates: dict[str, Any] = {}
    for raw_key, value in overrides.items():
        key = str(raw_key)
        if "." not in key:
            raise ValueError(
                f"parameter override {key!r} must be prefixed with "
                "'smc.', 'risk.' or 'execution.'"
            )
        prefix, field = key.split(".", 1)
        if prefix == "smc":
            smc_updates[field] = value
        elif prefix == "risk":
            risk_updates[field] = value
        elif prefix == "execution":
            execution_updates[field] = value
        else:
            raise ValueError(f"unknown parameter prefix {prefix!r}")

    update: dict[str, Any] = {}
    if smc_updates:
        update["smc"] = SMCConfig(**{**config.smc.model_dump(), **smc_updates})
    if risk_updates:
        update["risk"] = RiskConfig(**{**config.risk.model_dump(), **risk_updates})
    if execution_updates:
        update["execution"] = ExecutionConfig(
            **{**config.execution.model_dump(), **execution_updates}
        )
    return config.model_copy(update=update)


@dataclass(frozen=True)
class SensitivityCandidate:
    params: dict[str, Any]
    train_metrics: TradeStats
    score: float
    selected: bool


@dataclass(frozen=True)
class SensitivityResult:
    optimize_on: str
    score_metric: str
    candidates: tuple[SensitivityCandidate, ...]
    best_params: dict[str, Any]
    validation_metrics: Optional[TradeStats]
    test_metrics: Optional[TradeStats]


def _metric_value(stats: TradeStats, name: str) -> float:
    value = getattr(stats, name)
    if value is None:
        return float("-inf")
    if isinstance(value, Decimal):
        return float(value)
    return float(value)


def parameter_sensitivity(
    dataset: MarketDataset,
    base_config: BacktestConfig,
    grid: Mapping[str, Sequence[Any]],
    split: DatasetSplit,
    *,
    optimize_on: str = "train",
    score_metric: str = "net_pnl",
) -> SensitivityResult:
    if optimize_on not in {"train", "validation"}:
        raise ValueError("optimize_on must be 'train' or 'validation'")
    if not grid:
        raise ValueError("parameter grid must not be empty")

    keys = sorted(grid)
    combos = [
        dict(zip(keys, values))
        for values in product(*(grid[key] for key in keys))
    ]
    if not combos:
        raise ValueError("parameter grid produced no combinations")

    selection_period = split.period(optimize_on)
    selection_dataset = dataset.slice(selection_period.start, selection_period.end)

    candidates: list[SensitivityCandidate] = []
    best_index = 0
    best_score = float("-inf")
    for index, overrides in enumerate(combos):
        candidate_config = apply_parameter_overrides(base_config, overrides)
        result = run_backtest(selection_dataset, candidate_config)
        stats = compute_metrics(
            result.trades, initial_balance=result.initial_balance
        )
        score = _metric_value(stats, score_metric)
        candidates.append(
            SensitivityCandidate(
                params=overrides,
                train_metrics=stats,
                score=score,
                selected=False,
            )
        )
        if score > best_score:
            best_score = score
            best_index = index

    best = candidates[best_index]
    best_config = apply_parameter_overrides(base_config, best.params)

    validation_dataset = dataset.slice(
        split.validation.start, split.validation.end
    )
    validation_result = run_backtest(validation_dataset, best_config)
    validation_stats = compute_metrics(
        validation_result.trades, initial_balance=validation_result.initial_balance
    )

    test_dataset = dataset.slice(split.test.start, split.test.end)
    test_result = run_backtest(test_dataset, best_config)
    test_stats = compute_metrics(
        test_result.trades, initial_balance=test_result.initial_balance
    )

    marked = tuple(
        SensitivityCandidate(
            params=candidate.params,
            train_metrics=candidate.train_metrics,
            score=candidate.score,
            selected=(index == best_index),
        )
        for index, candidate in enumerate(candidates)
    )
    return SensitivityResult(
        optimize_on=optimize_on,
        score_metric=score_metric,
        candidates=marked,
        best_params=best.params,
        validation_metrics=validation_stats,
        test_metrics=test_stats,
    )
