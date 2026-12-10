from __future__ import annotations

from decimal import Decimal

from aeigis.smc import analyze_structure, canonical_json
from tests.unit.smc_fixtures import (
    AS_OF,
    bullish_h4,
    cfg,
    m15_bos,
    m15_choch,
    ranging_h4,
)


def test_known_bullish_bos() -> None:
    candles = m15_bos()
    structure = analyze_structure(candles, cfg(), candles[3].close_time)
    assert len(structure.events) == 1
    event = structure.events[0]
    assert event.kind.value == "BOS"
    assert event.direction.value == "BULLISH"
    assert event.break_index == 3
    assert event.break_time == candles[3].close_time
    assert event.break_close == Decimal("1.1180")
    assert event.reference_price == Decimal("1.1100")
    assert event.reference_swing.index == 1
    assert event.confirmed_time == event.break_time


def test_choch_after_bos() -> None:
    candles = m15_choch()
    structure = analyze_structure(candles, cfg(), candles[6].close_time)
    assert [e.kind.value for e in structure.events] == ["BOS", "CHoCH"]
    assert [e.direction.value for e in structure.events] == ["BULLISH", "BEARISH"]
    assert structure.events[1].break_index == 6
    assert structure.trend.value == "BEARISH"


def test_trend_and_range_classification() -> None:
    bullish = analyze_structure(bullish_h4(), cfg(), AS_OF)
    assert bullish.trend.value == "BULLISH"
    ranging = analyze_structure(ranging_h4(), cfg(), AS_OF)
    assert ranging.trend.value == "RANGING"


def test_structure_never_uses_an_unclosed_or_future_candle() -> None:
    candles = m15_bos()
    as_of = candles[2].close_time
    structure = analyze_structure(candles, cfg(), as_of)
    assert structure.events == ()

    mutated = list(candles)
    mutated[3] = mutated[3].model_copy(
        update={
            "open": Decimal("1.0000"),
            "high": Decimal("2.0000"),
            "low": Decimal("0.9000"),
            "close": Decimal("1.9000"),
        }
    )
    assert canonical_json(analyze_structure(candles, cfg(), as_of)) == canonical_json(
        analyze_structure(mutated, cfg(), as_of)
    )


def test_events_respect_confirmation_ordering() -> None:
    structure = analyze_structure(bullish_h4(), cfg(), AS_OF)
    assert structure.events
    for event in structure.events:
        assert event.break_time <= AS_OF
        assert event.reference_swing.confirmed_time <= event.break_time
        assert event.confirmed_time >= event.break_time
