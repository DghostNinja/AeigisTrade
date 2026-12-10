from __future__ import annotations

import pytest

from aeigis.contracts.enums import Timeframe
from aeigis.smc import (
    detect_fvgs,
    liquidity_context_from,
    premium_discount_from_closed,
)
from tests.unit.smc_fixtures import H4_START, cfg, make_series, mirror_rows

BULLISH_GAP_ROWS = [
    ("1.0950", "1.1000", "1.0900", "1.0980"),
    ("1.0980", "1.1120", "1.0960", "1.1110"),
    ("1.1110", "1.1150", "1.1080", "1.1130"),
    ("1.1130", "1.1140", "1.1040", "1.1050"),
    ("1.1050", "1.1060", "1.0990", "1.1000"),
]


def test_premium_discount_requires_candles() -> None:
    with pytest.raises(ValueError):
        premium_discount_from_closed([], cfg())


def test_bullish_fvg_lifecycle() -> None:
    candles = make_series(Timeframe.H4, BULLISH_GAP_ROWS, H4_START)
    early = detect_fvgs(candles, cfg(), candles[3].close_time)
    assert len(early) == 1
    assert early[0].direction.value == "BULLISH"
    assert early[0].lower < early[0].upper
    assert early[0].filled is False

    filled = detect_fvgs(candles, cfg(), candles[4].close_time)
    assert filled[0].filled is True
    assert filled[0].filled_time == candles[4].close_time


def test_bearish_fvg_lifecycle_via_mirror() -> None:
    candles = make_series(
        Timeframe.H4, mirror_rows(BULLISH_GAP_ROWS), H4_START
    )
    early = detect_fvgs(candles, cfg(), candles[3].close_time)
    assert early[0].direction.value == "BEARISH"
    filled = detect_fvgs(candles, cfg(), candles[4].close_time)
    assert filled[0].filled is True


def test_liquidity_context_splits_above_and_below() -> None:
    from aeigis.smc import compute_bias

    candles = make_series(Timeframe.H4, BULLISH_GAP_ROWS, H4_START)
    result = compute_bias(candles, cfg(), candles[4].close_time)
    assert result.liquidity.buy_side_levels
    assert result.liquidity.nearest_above is not None
    assert liquidity_context_from((), candles[-1].close).nearest_above is None
