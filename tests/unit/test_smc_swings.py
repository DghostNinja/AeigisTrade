from __future__ import annotations

from datetime import datetime, timezone

from aeigis.contracts.enums import Timeframe
from aeigis.smc import detect_swings
from tests.unit.smc_fixtures import (
    AS_OF,
    H4_START,
    cfg,
    make_series,
    m15_bos,
)

UTC = timezone.utc
PIVOT_ROWS = [
    ("1.0980", "1.1000", "1.0950", "1.0980"),
    ("1.0990", "1.1030", "1.0970", "1.1010"),
    ("1.1010", "1.1200", "1.1000", "1.1150"),
    ("1.1150", "1.1040", "1.0990", "1.1010"),
    ("1.1010", "1.1010", "1.0960", "1.0990"),
]


def test_swing_is_hidden_until_right_side_bars_close() -> None:
    candles = m15_bos()
    before = detect_swings(candles, cfg(), candles[1].close_time)
    assert before == ()

    after = detect_swings(candles, cfg(), candles[2].close_time)
    highs = [s for s in after if s.kind.value == "HIGH"]
    assert len(highs) == 1
    assert highs[0].index == 1
    assert str(highs[0].price) == "1.1100"
    assert highs[0].confirmed_time == candles[2].close_time


def test_swing_lookback_is_configurable_and_moves_confirmation() -> None:
    candles = make_series(Timeframe.H4, PIVOT_ROWS, H4_START)
    as_of = candles[4].close_time
    fast = detect_swings(candles, cfg(swing_lookback=1), as_of)
    slow = detect_swings(candles, cfg(swing_lookback=2), as_of)

    fast_pivot = [s for s in fast if s.kind.value == "HIGH" and s.index == 2][0]
    slow_pivot = [s for s in slow if s.kind.value == "HIGH" and s.index == 2][0]
    assert fast_pivot.confirmed_time == candles[3].close_time
    assert slow_pivot.confirmed_time == candles[4].close_time

    assert detect_swings(candles, cfg(swing_lookback=2), candles[3].close_time) == ()


def test_insufficient_candles_yield_no_swings() -> None:
    assert detect_swings([], cfg(), AS_OF) == ()
    candles = m15_bos()[:1]
    assert detect_swings(candles, cfg(), AS_OF) == ()


def test_every_exposed_swing_is_confirmed_at_or_before_as_of() -> None:
    from tests.unit.smc_fixtures import bullish_h4

    swings = detect_swings(bullish_h4(), cfg(), AS_OF)
    assert swings
    assert all(swing.confirmed_time <= AS_OF for swing in swings)
