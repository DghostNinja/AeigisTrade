from __future__ import annotations

from decimal import Decimal

from aeigis.smc import (
    OBDefinition,
    OBStatus,
    analyze_structure,
    build_order_blocks,
)
from tests.unit.smc_fixtures import cfg, m15_bos, m15_choch, m15_lifecycle


def _blocks_at(candles, as_of, **overrides):
    config = cfg(**overrides)
    structure = analyze_structure(candles, config, as_of)
    return structure, build_order_blocks(candles, structure, config, as_of)


def test_known_order_block_from_bos() -> None:
    candles = m15_bos()
    as_of = candles[3].close_time
    structure, blocks = _blocks_at(candles, as_of)
    assert len(blocks) == 1
    ob = blocks[0]
    assert ob.direction.value == "BULLISH"
    assert ob.low == Decimal("1.0990")
    assert ob.high == Decimal("1.1060")
    assert ob.status is OBStatus.FRESH
    assert ob.origin_event_id == structure.events[0].event_id
    assert ob.origin_event_kind.value == "BOS"
    assert ob.origin_break_index == 3
    assert ob.formed_index == 2
    assert ob.formed_time == candles[2].close_time
    assert ob.confirmed_time == candles[3].close_time
    assert ob.displacement_ratio >= cfg().displacement_threshold


def test_order_block_definition_is_configurable() -> None:
    candles = m15_bos()
    as_of = candles[3].close_time
    _, wick_blocks = _blocks_at(candles, as_of, ob_definition=OBDefinition.WICK)
    _, body_blocks = _blocks_at(candles, as_of, ob_definition=OBDefinition.BODY)
    assert (wick_blocks[0].low, wick_blocks[0].high) == (
        Decimal("1.0990"),
        Decimal("1.1060"),
    )
    assert (body_blocks[0].low, body_blocks[0].high) == (
        Decimal("1.1000"),
        Decimal("1.1050"),
    )


def test_lifecycle_fresh_partial_full_invalidated() -> None:
    candles = m15_lifecycle()
    expectations = [
        (3, OBStatus.FRESH, 0),
        (4, OBStatus.PARTIALLY_MITIGATED, 1),
        (5, OBStatus.FULLY_MITIGATED, 2),
        (6, OBStatus.INVALIDATED, 3),
    ]
    for index, expected_status, transitions in expectations:
        as_of = candles[index].close_time
        _, blocks = _blocks_at(candles, as_of)
        ob = [
            b
            for b in blocks
            if b.origin_break_index == 3 and b.direction.value == "BULLISH"
        ][0]
        assert ob.status is expected_status
        assert len(ob.mitigation_times) == transitions
        if expected_status is OBStatus.FULLY_MITIGATED:
            assert ob.fully_mitigated_time == candles[5].close_time
            assert ob.invalidated_time is None
        if expected_status is OBStatus.INVALIDATED:
            assert ob.invalidated_time == candles[6].close_time


def test_order_block_is_not_created_before_break_confirmation() -> None:
    candles = m15_bos()
    _, blocks = _blocks_at(candles, candles[2].close_time)
    assert blocks == ()


def test_displacement_threshold_gates_order_block() -> None:
    candles = m15_bos()
    _, blocks = _blocks_at(
        candles, candles[3].close_time, displacement_threshold=100.0
    )
    assert blocks == ()


def test_mitigation_rule_changes_measured_penetration() -> None:
    candles = m15_lifecycle()
    as_of = candles[4].close_time
    _, wick_blocks = _blocks_at(candles, as_of, mitigation_rule="WICK")
    _, close_blocks = _blocks_at(candles, as_of, mitigation_rule="CLOSE")
    assert wick_blocks[0].penetration > close_blocks[0].penetration
    assert wick_blocks[0].status is OBStatus.PARTIALLY_MITIGATED
    assert close_blocks[0].status is OBStatus.PARTIALLY_MITIGATED


def test_choch_order_blocks_are_configurable() -> None:
    candles = m15_choch()
    as_of = candles[6].close_time
    _, with_choch = _blocks_at(candles, as_of, ob_from_choch=True)
    _, without_choch = _blocks_at(candles, as_of, ob_from_choch=False)
    assert any(b.origin_event_kind.value == "CHoCH" for b in with_choch)
    assert all(b.origin_event_kind.value != "CHoCH" for b in without_choch)
