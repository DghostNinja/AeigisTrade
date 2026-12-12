from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from aeigis.contracts.enums import Side, Venue
from aeigis.risk import SessionWindow, TradeOutcome, evaluate
from tests.unit.risk_fixtures import (
    NOW,
    check,
    loss_outcomes,
    make_config,
    make_position,
    make_request,
    make_spec,
)


def test_kill_switch_blocks_everything() -> None:
    decision = evaluate(make_request(kill_switch=True))
    assert not decision.approved
    assert not check(decision, "kill_switch").passed


def test_spec_must_match_proposal() -> None:
    decision = evaluate(make_request(spec=make_spec(symbol="GBP/USD")))
    assert not decision.approved
    assert not check(decision, "spec_match").passed


def test_stale_market_data_is_rejected() -> None:
    decision = evaluate(
        make_request(market_data_time=NOW - timedelta(seconds=61))
    )
    assert not decision.approved
    assert not check(decision, "data_freshness").passed


def test_missing_market_data_timestamp_is_rejected() -> None:
    decision = evaluate(make_request(market_data_time=None))
    assert not decision.approved
    assert not check(decision, "data_freshness").passed


def test_incomplete_market_data_is_rejected() -> None:
    decision = evaluate(make_request(data_complete=False))
    assert not decision.approved
    assert not check(decision, "data_completeness").passed


def test_session_filter_rejects_outside_window() -> None:
    config = make_config(
        trading_sessions=(
            SessionWindow(start="13:00", end="17:00", weekdays=(0,)),
        )
    )
    decision = evaluate(make_request(), config)
    assert not decision.approved
    assert not check(decision, "trading_session").passed


def test_session_filter_accepts_inside_window() -> None:
    config = make_config(
        trading_sessions=(
            SessionWindow(start="08:00", end="17:00", weekdays=(0,)),
        )
    )
    decision = evaluate(make_request(), config)
    assert decision.approved


def test_missing_stop_loss_is_rejected() -> None:
    decision = evaluate(make_request(stop_loss=None))
    assert not decision.approved
    assert not check(decision, "stop_loss_present").passed
    assert not check(decision, "stop_loss_side").passed


def test_wrong_side_stop_loss_is_rejected() -> None:
    decision = evaluate(make_request(stop_loss=Decimal("1.1050")))
    assert not decision.approved
    assert not check(decision, "stop_loss_side").passed


def test_missing_take_profit_is_rejected() -> None:
    decision = evaluate(make_request(take_profit=None))
    assert not decision.approved
    assert not check(decision, "take_profit_present").passed


def test_wrong_side_take_profit_is_rejected() -> None:
    decision = evaluate(make_request(take_profit=Decimal("1.0900")))
    assert not decision.approved
    assert not check(decision, "take_profit_side").passed


def test_rr_below_minimum_is_rejected() -> None:
    decision = evaluate(make_request(take_profit=Decimal("1.1050")))
    assert not decision.approved
    assert not check(decision, "risk_reward").passed


def test_max_concurrent_positions_is_rejected_at_boundary() -> None:
    decision = evaluate(
        make_request(
            open_positions=(
                make_position(entry_price="1.1040"),
                make_position(entry_price="1.1030"),
            )
        )
    )
    assert not decision.approved
    assert not check(decision, "max_concurrent").passed


def test_total_exposure_limit_is_rejected() -> None:
    decision = evaluate(
        make_request(), make_config(max_total_exposure_pct=Decimal("100"))
    )
    assert not decision.approved
    assert not check(decision, "max_exposure").passed


def test_correlated_position_limit_is_rejected() -> None:
    config = make_config(
        correlation_groups={"USD": ("EUR/USD", "GBP/USD")},
        max_correlated_positions=1,
    )
    decision = evaluate(
        make_request(open_positions=(make_position(symbol="GBP/USD"),)), config
    )
    assert not decision.approved
    assert not check(decision, "correlated_positions").passed


def test_averaging_down_is_rejected() -> None:
    decision = evaluate(
        make_request(open_positions=(make_position(entry_price="1.1050"),))
    )
    assert not decision.approved
    assert not check(decision, "no_averaging_down").passed


def test_averaging_down_guard_can_be_disabled() -> None:
    decision = evaluate(
        make_request(open_positions=(make_position(entry_price="1.1050"),)),
        make_config(forbid_averaging_down=False),
    )
    assert decision.approved


def test_short_averaging_down_is_rejected() -> None:
    decision = evaluate(
        make_request(
            side=Side.SHORT,
            entry_price=Decimal("1.1000"),
            stop_loss=Decimal("1.1050"),
            take_profit=Decimal("1.0900"),
            open_positions=(
                make_position(
                    side=Side.SHORT,
                    entry_price="1.0950",
                ),
            ),
        )
    )
    assert not decision.approved
    assert not check(decision, "no_averaging_down").passed


def test_account_leverage_is_used_for_margin_check() -> None:
    decision = evaluate(
        make_request(
            free_margin=Decimal("100"),
            account_leverage=Decimal("10"),
        )
    )
    assert not decision.approved
    assert not check(decision, "margin").passed


def test_trailing_loss_count_stops_at_a_win() -> None:
    outcomes = (
        TradeOutcome(won=False),
        TradeOutcome(won=True),
        TradeOutcome(won=False),
    )
    decision = evaluate(make_request(recent_outcomes=outcomes))
    assert decision.approved
    assert check(decision, "consecutive_losses").observed == "1"


def test_consecutive_loss_protection_boundary() -> None:
    blocked = evaluate(make_request(recent_outcomes=loss_outcomes(3)))
    assert not blocked.approved
    assert not check(blocked, "consecutive_losses").passed

    allowed = evaluate(make_request(recent_outcomes=loss_outcomes(2)))
    assert allowed.approved
    assert check(allowed, "consecutive_losses").passed


def test_no_size_increase_after_loss() -> None:
    decision = evaluate(
        make_request(
            recent_outcomes=loss_outcomes(1),
            previous_trade_volume=Decimal("0.05"),
            previous_trade_risk=Decimal("25"),
            previous_trade_symbol="EUR/USD",
        )
    )
    assert not decision.approved
    assert not check(decision, "size_increase_after_losses").passed


def test_size_increase_after_loss_guard_can_be_disabled() -> None:
    decision = evaluate(
        make_request(
            recent_outcomes=loss_outcomes(1),
            previous_trade_volume=Decimal("0.05"),
            previous_trade_risk=Decimal("25"),
            previous_trade_symbol="EUR/USD",
        ),
        make_config(forbid_size_increase_after_losses=False),
    )
    assert decision.approved


def test_martingale_escalation_during_loss_streak_is_rejected() -> None:
    decision = evaluate(
        make_request(
            recent_outcomes=loss_outcomes(2),
            previous_trade_volume=Decimal("0.05"),
            previous_trade_risk=Decimal("25"),
            previous_trade_symbol="EUR/USD",
        ),
        make_config(forbid_size_increase_after_losses=False),
    )
    assert not decision.approved
    assert not check(decision, "no_martingale").passed


def test_loss_size_guard_is_risk_normalized_across_instruments() -> None:
    """A larger raw volume on a bigger instrument is allowed if risk is lower.

    Regression: the guard previously compared 0.13 BTC against 10.28 ETH and
    wrongly rejected the smaller-risk trade.
    """
    eth_spec = make_spec(
        symbol="ETH/USDT",
        venue=Venue.CCXT,
        base_asset="ETH",
        quote_asset="USDT",
        contract_size=Decimal("1"),
        tick_size=Decimal("0.01"),
        tick_value=Decimal("0.01"),
        currency="USDT",
        min_volume=Decimal("0.01"),
        max_volume=Decimal("1000"),
        volume_step=Decimal("0.01"),
        leverage=None,
    )
    decision = evaluate(
        make_request(
            symbol="ETH/USDT",
            venue=Venue.CCXT,
            spec=eth_spec,
            entry_price=Decimal("2000"),
            stop_loss=Decimal("1990"),
            take_profit=Decimal("2020"),
            recent_outcomes=loss_outcomes(1),
            previous_trade_volume=Decimal("0.13"),
            previous_trade_risk=Decimal("100"),
            previous_trade_symbol="BTC/USDT",
        )
    )
    guard = check(decision, "size_increase_after_losses")
    assert guard.passed
    assert "monetary risk" in guard.detail
    assert decision.approved


def test_loss_size_guard_still_blocks_a_real_risk_increase() -> None:
    eth_spec = make_spec(
        symbol="ETH/USDT",
        venue=Venue.CCXT,
        base_asset="ETH",
        quote_asset="USDT",
        contract_size=Decimal("1"),
        tick_size=Decimal("0.01"),
        tick_value=Decimal("0.01"),
        currency="USDT",
        min_volume=Decimal("0.01"),
        max_volume=Decimal("1000"),
        volume_step=Decimal("0.01"),
        leverage=None,
    )
    decision = evaluate(
        make_request(
            symbol="ETH/USDT",
            venue=Venue.CCXT,
            spec=eth_spec,
            entry_price=Decimal("2000"),
            stop_loss=Decimal("1990"),
            take_profit=Decimal("2020"),
            recent_outcomes=loss_outcomes(1),
            previous_trade_volume=Decimal("10.28"),
            previous_trade_risk=Decimal("10"),
            previous_trade_symbol="BTC/USDT",
        )
    )
    assert not decision.approved
    assert not check(decision, "size_increase_after_losses").passed


def test_daily_loss_limit_rejects_exact_boundary() -> None:
    decision = evaluate(
        make_request(realized_pnl_today=Decimal("-200"))
    )
    assert not decision.approved
    assert not check(decision, "daily_loss").passed


def test_daily_loss_limit_accounts_for_proposed_risk() -> None:
    decision = evaluate(
        make_request(realized_pnl_today=Decimal("-160"))
    )
    assert not decision.approved
    assert not check(decision, "daily_loss").passed


def test_weekly_loss_limit_is_rejected() -> None:
    decision = evaluate(
        make_request(realized_pnl_week=Decimal("-500"))
    )
    assert not decision.approved
    assert not check(decision, "weekly_loss").passed


def test_drawdown_limit_is_rejected() -> None:
    decision = evaluate(
        make_request(equity=Decimal("10000"), peak_equity=Decimal("13000"))
    )
    assert not decision.approved
    assert not check(decision, "drawdown").passed


def test_insufficient_margin_is_rejected_for_leveraged_instrument() -> None:
    decision = evaluate(
        make_request(
            free_margin=Decimal("100"),
            spec=make_spec(leverage=Decimal("10")),
        )
    )
    assert not decision.approved
    assert not check(decision, "margin").passed


def test_liquidation_distance_guard_is_rejected() -> None:
    config = make_config(max_total_exposure_pct=Decimal("100000"))
    decision = evaluate(
        make_request(
            equity=Decimal("1000"),
            balance=Decimal("1000"),
            peak_equity=Decimal("1000"),
            free_margin=Decimal("1000"),
            existing_exposure=Decimal("100000"),
            stop_loss=Decimal("1.0500"),
            take_profit=Decimal("1.2000"),
            spec=make_spec(
                leverage=Decimal("10"),
                min_volume=Decimal("0.0001"),
                volume_step=Decimal("0.0001"),
            ),
        ),
        config,
    )
    assert decision.final_volume is not None
    assert not decision.approved
    assert not check(decision, "liquidation_distance").passed


def test_approve_decision_reports_every_computed_number() -> None:
    decision = evaluate(make_request())
    assert decision.approved
    assert decision.outcome.value == "APPROVED"
    assert decision.config_hash
    assert decision.input_hash
    assert decision.final_volume is not None
    assert decision.monetary_risk is not None
    assert decision.risk_pct_of_equity is not None
    assert decision.gross_rr is not None
    assert decision.effective_rr is not None
    assert decision.effective_risk_price is not None
    assert decision.effective_reward_price is not None
    assert decision.costs is not None
    assert decision.exposure is not None
    assert decision.checks
    assert all(item.passed for item in decision.checks)
    assert decision.failed_checks == ()
    assert decision.reasons == ()
    assert decision.limits["risk_per_trade_pct"] == "0.5"
