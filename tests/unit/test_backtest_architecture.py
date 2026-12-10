from __future__ import annotations

import inspect

import aeigis.backtest.engine as engine_module
from aeigis.backtest import run_backtest
from aeigis.risk.engine import evaluate as risk_evaluate
from aeigis.smc.mtf import analyze as smc_analyze
from tests.unit.backtest_fixtures import WIN_ROWS, signal_config, signal_dataset


def test_engine_reuses_the_production_smc_and_risk_functions() -> None:
    assert engine_module.analyze is smc_analyze
    assert engine_module.evaluate is risk_evaluate


def test_engine_does_not_reimplement_analysis_or_risk(monkeypatch) -> None:
    calls = {"analyze": 0, "evaluate": 0}

    def wrapped_analyze(*args, **kwargs):
        calls["analyze"] += 1
        return smc_analyze(*args, **kwargs)

    def wrapped_evaluate(*args, **kwargs):
        calls["evaluate"] += 1
        return risk_evaluate(*args, **kwargs)

    monkeypatch.setattr(engine_module, "analyze", wrapped_analyze)
    monkeypatch.setattr(engine_module, "evaluate", wrapped_evaluate)
    result = run_backtest(signal_dataset(m5_rows=WIN_ROWS), signal_config())
    assert calls["analyze"] > 0
    assert calls["evaluate"] > 0
    assert len(result.trades) == 1


def test_engine_source_contains_no_definitions_of_smc_or_risk_logic() -> None:
    source = inspect.getsource(engine_module)
    for forbidden in (
        "def detect_swings",
        "def detect_structure",
        "def build_order_blocks",
        "def confirm_setup",
        "def evaluate(",
        "def decide(",
    ):
        assert forbidden not in source
