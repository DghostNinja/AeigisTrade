"""The live analyst must plan with the same preset config the backtest measured.

These tests pin the alignment: one preset name resolves to one full
``BacktestConfig`` (SMC gates, risk profile, execution rules), and the analyst
uses that config for the plan it sends to the phone.
"""
from __future__ import annotations

from decimal import Decimal

import pytest

from aeigis.analyst.config import AnalystConfig
from aeigis.analyst.monitor import AnalystMonitor
from aeigis.analyst.notify import NullNotifier
from aeigis.backtest.config import PRESET_NAMES, BacktestConfig, StopMode
from aeigis.smc.config import SMCPresets


def _analyst_config(tmp_path, **overrides) -> AnalystConfig:
    values = {
        "state_dir": str(tmp_path / "state"),
        "context_db_path": str(tmp_path / "ctx.db"),
        "risk_pct": Decimal("1.5"),
        "account_balance": Decimal("10000"),
    }
    values.update(overrides)
    return AnalystConfig(**values)


def _monitor(tmp_path, **overrides) -> AnalystMonitor:
    config = _analyst_config(tmp_path, **overrides)
    return AnalystMonitor(config, adapter=None, notifier=NullNotifier())


def test_preset_names_cover_every_builder():
    for name in PRESET_NAMES:
        config = BacktestConfig.for_preset(name)
        assert isinstance(config, BacktestConfig)


def test_unknown_preset_is_rejected():
    with pytest.raises(ValueError):
        BacktestConfig.for_preset("does-not-exist")


def test_every_registered_preset_reaches_the_backtest_cli():
    """A preset must not pass argparse and then die in a second mapping."""
    from aeigis.backtest.__main__ import build_parser

    parser = build_parser()
    for name in PRESET_NAMES:
        args = parser.parse_args(["--preset", name])
        assert args.preset == name
        assert isinstance(BacktestConfig.for_preset(name), BacktestConfig)


def test_tradeable_preset_keeps_the_measured_execution_rules():
    config = BacktestConfig.for_preset("tradeable")
    assert config.smc == SMCPresets.tradeable()
    assert config.execution.reward_multiple == Decimal("2.0")
    assert config.execution.stop_mode is StopMode.STRUCTURE
    assert config.execution.breakeven_at_r == Decimal("1.0")


def test_tradeable_quality_preset_uses_quality_entries():
    config = BacktestConfig.for_preset("tradeable_quality")
    assert config.smc == SMCPresets.tradeable_quality()
    assert config.execution == BacktestConfig.for_preset("tradeable").execution


def test_tcr_hours_preset_restores_the_playbook_windows():
    config = BacktestConfig.for_preset("tradeable_tcr_hours")
    assert config.smc == SMCPresets.tradeable_tcr_hours()
    assert config.smc.trade_windows == ("08:00-10:00", "13:00-15:00")
    # Every entry rule except the session window matches the tradeable preset.
    assert config.smc.swing_lookback == SMCPresets.tradeable().swing_lookback
    assert config.smc.displacement_threshold == SMCPresets.tradeable().displacement_threshold
    assert config.execution == BacktestConfig.for_preset("tradeable").execution


def test_analyst_defaults_to_the_playbook_hours_preset(tmp_path):
    monitor = _monitor(tmp_path)
    assert monitor.preset_config.smc == SMCPresets.tradeable_tcr_hours()
    assert monitor.smc_config == SMCPresets.tradeable_tcr_hours()
    assert monitor.smc_config.trade_windows == ("08:00-10:00", "13:00-15:00")


def test_analyst_plan_config_keeps_preset_exits_and_analyst_risk(tmp_path):
    monitor = _monitor(tmp_path, smc_preset="tradeable")
    plan_config = monitor._plan_config()

    # Entries and exits come from the measured preset.
    assert plan_config.smc == SMCPresets.tradeable()
    assert plan_config.execution.reward_multiple == Decimal("2.0")
    assert plan_config.execution.stop_mode is StopMode.STRUCTURE
    assert plan_config.execution.breakeven_at_r == Decimal("1.0")

    # Risk stays under the analyst's control.
    assert plan_config.risk.risk_per_trade_pct == Decimal("1.5")
    assert plan_config.initial_balance == Decimal("10000")


def test_analyst_reward_override_wins_when_set(tmp_path):
    monitor = _monitor(tmp_path, smc_preset="tradeable", reward_multiple=Decimal("3"))
    plan_config = monitor._plan_config()
    assert plan_config.execution.reward_multiple == Decimal("3")
    assert plan_config.execution.stop_mode is StopMode.STRUCTURE


def test_analyst_rejects_unknown_preset(tmp_path):
    with pytest.raises(ValueError):
        _monitor(tmp_path, smc_preset="nope")


def test_evidence_recorder_uses_the_same_preset_config(tmp_path):
    from aeigis.evidence.recorder import EvidenceRecorder
    from aeigis.evidence.store import EvidenceStore

    store = EvidenceStore(str(tmp_path / "evidence.db"))
    recorder = EvidenceRecorder(
        adapter=object(),
        store=store,
        watchlist=("frxEURGBP",),
        preset="tradeable",
    )
    assert recorder.preset == "tradeable"
    assert recorder.config.smc == SMCPresets.tradeable()
    assert recorder.config.execution == BacktestConfig.for_preset("tradeable").execution

    with pytest.raises(ValueError):
        EvidenceRecorder(
            adapter=object(),
            store=store,
            watchlist=("frxEURGBP",),
            preset="nope",
        )
