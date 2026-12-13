"""The tradeable preset must actually fire on the core-SMC fixture."""
from __future__ import annotations

from decimal import Decimal

from aeigis.backtest import run_backtest
from aeigis.backtest.config import BacktestConfig, ExecutionConfig, StopMode
from aeigis.risk import RiskConfig
from aeigis.smc.config import SMCPresets
from tests.unit.backtest_fixtures import WIN_ROWS, signal_dataset


def _config() -> BacktestConfig:
    return BacktestConfig.tradeable()


def test_tradeable_preset_uses_core_smc_and_simple_risk() -> None:
    config = _config()
    smc = config.smc
    assert smc.require_liquidity_sweep is False
    assert smc.require_inducement is False
    assert smc.require_fvg_in_ob is False
    assert smc.require_premium_discount_entry is False
    assert smc.require_trade_window is True
    assert smc.target_r_multiple == 3.0
    assert smc.rejection_close_beyond_midpoint is False
    assert isinstance(config.risk, RiskConfig)
    assert config.risk.forbid_size_increase_after_losses is False
    assert config.execution.stop_mode is StopMode.STRUCTURE
    assert config.execution.reward_multiple == Decimal("2.0")
    assert config.execution.breakeven_at_r == Decimal("1.0")


def test_tradeable_preset_produces_a_trade_on_the_fixture() -> None:
    result = run_backtest(signal_dataset(m5_rows=WIN_ROWS), _config())
    assert len(result.trades) >= 1
    assert all(trade.setup_id for trade in result.trades)
    assert result.rejected == ()


def test_tradeable_preset_is_deterministic() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    first = run_backtest(dataset, _config())
    second = run_backtest(dataset, _config())
    assert first.trades == second.trades
    assert first.equity_curve == second.equity_curve
    assert first.config_hash == second.config_hash


def test_tradeable_preset_factory_matches_named_preset() -> None:
    factory = BacktestConfig.tradeable()
    named = BacktestConfig.tcr(
        smc=SMCPresets.tradeable(),
        risk=RiskConfig.simple(),
        execution=ExecutionConfig(
            reward_multiple=Decimal("2.0"),
            stop_mode=StopMode.STRUCTURE,
            breakeven_at_r=Decimal("1.0"),
        ),
    )
    assert factory.config_hash == named.config_hash
