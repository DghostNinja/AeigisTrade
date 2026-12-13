"""Simple fixed-fractional risk profile: sizing, daily reset, martingale guard."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from aeigis.backtest.account import Account
from aeigis.risk import RiskConfig, evaluate
from tests.unit.backtest_fixtures import make_closed_trade
from tests.unit.risk_fixtures import (
    check,
    loss_outcomes,
    make_config,
    make_request,
)

UTC = timezone.utc


def test_simple_profile_is_fixed_fractional_and_disables_progressive_lock() -> None:
    config = RiskConfig.simple()
    assert config.risk_per_trade_pct == Decimal("1.0")
    assert config.forbid_size_increase_after_losses is False
    assert config.forbid_martingale is True
    assert config.max_consecutive_losses > 100
    assert config.max_concurrent_positions == 3

    decision = evaluate(make_request(), config)
    assert decision.approved
    assert decision.final_volume == Decimal("0.2")
    assert decision.risk_pct_of_equity is not None
    assert Decimal("0.9") <= decision.risk_pct_of_equity <= Decimal("1.01")
    assert check(decision, "stop_loss_side").passed


def test_simple_profile_does_not_lock_out_after_many_losses() -> None:
    config = RiskConfig.simple()
    request = make_request(
        recent_outcomes=loss_outcomes(5),
        previous_trade_volume=Decimal("0.2"),
        previous_trade_risk=Decimal("100"),
        previous_trade_symbol="EUR/USD",
    )
    decision = evaluate(request, config)
    assert decision.approved
    assert check(decision, "consecutive_losses").passed
    assert check(decision, "size_increase_after_losses").passed
    assert check(decision, "no_martingale").passed

    # The old default progressive lock would have rejected this streak.
    assert not evaluate(request, make_config()).approved


def test_daily_loss_budget_resets_at_the_utc_day_boundary() -> None:
    config = RiskConfig.simple()
    account = Account(Decimal("10000"))
    account.closed.append(
        make_closed_trade(
            net_pnl="-600",
            risk_amount="100",
            entry_time=datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
            exit_time=datetime(2026, 6, 1, 11, 0, tzinfo=UTC),
        )
    )
    same_day = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    next_day = datetime(2026, 6, 2, 12, 0, tzinfo=UTC)
    assert account.realized_today(same_day) == Decimal("-600")
    assert account.realized_today(next_day) == Decimal("0")

    blocked = evaluate(
        make_request(realized_pnl_today=account.realized_today(same_day)), config
    )
    assert not blocked.approved
    assert not check(blocked, "daily_loss").passed

    allowed = evaluate(
        make_request(realized_pnl_today=account.realized_today(next_day)), config
    )
    assert allowed.approved
    assert check(allowed, "daily_loss").passed


def test_martingale_guard_blocks_only_a_genuine_size_increase() -> None:
    config = RiskConfig.simple()

    within = evaluate(
        make_request(
            recent_outcomes=loss_outcomes(2),
            previous_trade_volume=Decimal("0.2"),
            previous_trade_risk=Decimal("100"),
            previous_trade_symbol="EUR/USD",
        ),
        config,
    )
    assert within.approved
    assert check(within, "no_martingale").passed

    increased = evaluate(
        make_request(
            recent_outcomes=loss_outcomes(2),
            previous_trade_volume=Decimal("0.05"),
            previous_trade_risk=Decimal("50"),
            previous_trade_symbol="EUR/USD",
        ),
        config,
    )
    assert not increased.approved
    assert not check(increased, "no_martingale").passed
    assert "20% tolerance" in check(increased, "no_martingale").detail
