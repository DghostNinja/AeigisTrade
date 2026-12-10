from __future__ import annotations

from decimal import Decimal

from aeigis.contracts.enums import Timeframe
from aeigis.smc import compute_bias, premium_discount_from_closed
from tests.unit.smc_fixtures import (
    AS_OF,
    H4_START,
    bearish_h4,
    bullish_h4,
    cfg,
    make_series,
    ranging_h4,
)


def test_bullish_bias_with_premium_and_liquidity_context() -> None:
    result = compute_bias(bullish_h4(), cfg(), AS_OF)
    assert result.bias.value == "BULLISH"
    assert result.trend.value == "BULLISH"
    assert result.premium_discount.zone.value == "PREMIUM"
    assert result.liquidity.price == result.premium_discount.price
    assert result.liquidity.nearest_below is not None
    assert any("PREMIUM" in reason for reason in result.reasons)


def test_bearish_bias_is_mirror_and_discount() -> None:
    result = compute_bias(bearish_h4(), cfg(), AS_OF)
    assert result.bias.value == "BEARISH"
    assert result.trend.value == "BEARISH"
    assert result.premium_discount.zone.value == "DISCOUNT"
    assert result.liquidity.nearest_above is not None


def test_ranging_structure_returns_neutral_without_forcing_bias() -> None:
    result = compute_bias(ranging_h4(), cfg(), AS_OF)
    assert result.trend.value == "RANGING"
    assert result.bias.value == "NEUTRAL"
    assert any("ranging" in reason for reason in result.reasons)


def test_insufficient_structure_returns_neutral() -> None:
    candles = bullish_h4()[:2]
    result = compute_bias(candles, cfg(), candles[1].close_time)
    assert result.bias.value == "NEUTRAL"


def test_premium_discount_equilibrium_case() -> None:
    rows = [
        ("1.1000", "1.1100", "1.0900", "1.1000"),
        ("1.1000", "1.1080", "1.0920", "1.1000"),
        ("1.1000", "1.1060", "1.0940", "1.1000"),
    ]
    candles = make_series(Timeframe.H4, rows, H4_START)
    zone = premium_discount_from_closed(candles, cfg())
    assert zone.equilibrium == Decimal("1.1000")
    assert zone.zone.value == "EQUILIBRIUM"
