from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from aeigis.risk import RiskConfig, SessionWindow
from tests.unit.risk_fixtures import make_config

UTC = timezone.utc


def test_spec_defaults() -> None:
    config = RiskConfig()
    assert config.risk_per_trade_pct == Decimal("0.5")
    assert config.max_daily_loss_pct == Decimal("2")
    assert config.max_concurrent_positions == 2
    assert config.min_rr == Decimal("2")
    assert config.require_stop_loss is True
    assert config.forbid_averaging_down is True
    assert config.forbid_martingale is True
    assert config.forbid_size_increase_after_losses is True
    assert config.max_data_age_seconds == 60
    assert config.trading_sessions == ()


def test_config_hash_is_deterministic_frozen_and_sensitive() -> None:
    first = make_config()
    second = make_config()
    assert first.config_hash == second.config_hash
    assert len(first.config_hash) == 64

    with pytest.raises(ValidationError):
        first.risk_per_trade_pct = Decimal("1")

    assert make_config(risk_per_trade_pct="0.25").config_hash != first.config_hash
    assert make_config(min_rr="3").config_hash != first.config_hash
    assert (
        make_config(correlation_groups={"USD": ("EUR/USD",)}).config_hash
        != first.config_hash
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {"risk_per_trade_pct": "0"},
        {"risk_per_trade_pct": "-1"},
        {"risk_per_trade_pct": "3", "max_daily_loss_pct": "2"},
        {"max_daily_loss_pct": "0"},
        {"max_daily_loss_pct": "6", "max_weekly_loss_pct": "5"},
        {"max_weekly_loss_pct": "0"},
        {"max_weekly_loss_pct": "101"},
        {"max_concurrent_positions": 0},
        {"min_rr": "0"},
        {"min_rr": "-1"},
        {"max_consecutive_losses": 0},
        {"max_data_age_seconds": -1},
        {"max_total_exposure_pct": "0"},
        {"max_correlated_positions": -1},
        {"max_drawdown_pct": "0"},
        {"max_drawdown_pct": "101"},
        {"min_liquidation_distance_multiple": "0"},
        {"margin_buffer_pct": "-1"},
        {"margin_buffer_pct": "101"},
        {"correlation_groups": {"USD": ()}},
        {"correlation_groups": {"": ("EUR/USD",)}},
    ],
)
def test_invalid_configs_are_rejected(overrides) -> None:
    with pytest.raises(ValidationError):
        RiskConfig(**overrides)


@pytest.mark.parametrize(
    "window",
    [
        {"start": "bad", "end": "23:00"},
        {"start": "aa:bb", "end": "23:00"},
        {"start": "24:00", "end": "24:00"},
        {"start": "10:00", "end": "10:00"},
        {"start": "10:00", "end": "25:00"},
        {"start": "10:00", "end": "11:00", "weekdays": ()},
        {"start": "10:00", "end": "11:00", "weekdays": (7,)},
    ],
)
def test_invalid_session_windows_are_rejected(window) -> None:
    with pytest.raises(ValidationError):
        SessionWindow(**window)


def test_session_window_contains_regular_and_overnight() -> None:
    monday_day = SessionWindow(start="08:00", end="17:00", weekdays=(0,))
    assert monday_day.contains(datetime(2026, 6, 1, 12, 0, tzinfo=UTC))
    assert not monday_day.contains(datetime(2026, 6, 1, 18, 0, tzinfo=UTC))
    assert not monday_day.contains(datetime(2026, 6, 2, 12, 0, tzinfo=UTC))

    overnight = SessionWindow(start="22:00", end="06:00", weekdays=(0,))
    assert overnight.contains(datetime(2026, 6, 1, 23, 0, tzinfo=UTC))
    assert overnight.contains(datetime(2026, 6, 1, 2, 0, tzinfo=UTC))
    assert not overnight.contains(datetime(2026, 6, 1, 12, 0, tzinfo=UTC))
