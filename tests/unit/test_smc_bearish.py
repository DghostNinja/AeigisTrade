from __future__ import annotations

from dataclasses import replace

import pytest

from aeigis.contracts.enums import Timeframe
from aeigis.smc import (
    OBStatus,
    analyze_structure,
    build_order_blocks,
    compute_bias,
    confirm_setup,
    identify_setup,
    update_ob_lifecycle,
)
from tests.unit.smc_fixtures import (
    AS_OF,
    M15_BOS,
    M15_LIFECYCLE,
    M15_START,
    M5_CONFIRM,
    M5_START,
    bearish_h4,
    bullish_h4,
    cfg,
    make_series,
    m15_bos,
    mirror_rows,
)


def test_bearish_structure_trend() -> None:
    candles = make_series(Timeframe.M15, mirror_rows(M15_BOS), M15_START)
    structure = analyze_structure(candles, cfg(), candles[3].close_time)
    assert structure.trend.value == "BEARISH"
    assert structure.events[-1].direction.value == "BEARISH"


def test_bearish_order_block_lifecycle() -> None:
    candles = make_series(Timeframe.M15, mirror_rows(M15_LIFECYCLE), M15_START)
    expectations = [
        (3, OBStatus.FRESH),
        (4, OBStatus.PARTIALLY_MITIGATED),
        (5, OBStatus.FULLY_MITIGATED),
        (6, OBStatus.INVALIDATED),
    ]
    for index, expected in expectations:
        as_of = candles[index].close_time
        structure = analyze_structure(candles, cfg(), as_of)
        blocks = build_order_blocks(candles, structure, cfg(), as_of)
        ob = [
            b for b in blocks if b.origin_break_index == 3 and b.direction.value == "BEARISH"
        ][0]
        assert ob.status is expected


def test_zero_depth_ob_is_invalidated_defensively() -> None:
    candles = m15_bos()
    as_of = candles[3].close_time
    structure = analyze_structure(candles, cfg(), as_of)
    ob = build_order_blocks(candles, structure, cfg(), as_of)[0]
    degenerate = replace(ob, high=ob.low)
    updated = update_ob_lifecycle(degenerate, candles, cfg(), as_of)
    assert updated.status is OBStatus.INVALIDATED


def test_build_order_blocks_rejects_mismatched_as_of() -> None:
    candles = m15_bos()
    as_of = candles[3].close_time
    structure = analyze_structure(candles, cfg(), as_of)
    with pytest.raises(ValueError):
        build_order_blocks(candles, structure, cfg(), as_of.replace(second=1))


def test_bearish_setup_and_confirmation() -> None:
    m15 = make_series(Timeframe.M15, mirror_rows(M15_BOS), M15_START)
    m5 = make_series(Timeframe.M5, mirror_rows(M5_CONFIRM), M5_START)
    bias = compute_bias(bearish_h4(), cfg(), AS_OF)
    structure = analyze_structure(m15, cfg(), AS_OF)
    blocks = build_order_blocks(m15, structure, cfg(), AS_OF)
    setup = identify_setup(bias, m15, structure, blocks, (), cfg(), AS_OF)
    assert setup is not None and setup.direction.value == "BEARISH"
    confirmation = confirm_setup(
        setup, blocks[0], m5, m15, cfg(), AS_OF
    )
    assert confirmation.entry_confirmed is True


def test_setup_expires_after_ttl() -> None:
    m15 = m15_bos()
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    late = AS_OF.replace(hour=23)
    structure = analyze_structure(m15, cfg(), late)
    blocks = build_order_blocks(m15, structure, cfg(), late)
    setup = identify_setup(bias, m15, structure, blocks, (), cfg(), late)
    assert setup is not None
    assert setup.valid is False
    assert any("ttl" in reason for reason in setup.reasons)


def test_setup_records_fvg_references() -> None:
    from decimal import Decimal

    from aeigis.smc import Direction, FairValueGap

    m15 = m15_bos()
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    structure = analyze_structure(m15, cfg(), AS_OF)
    blocks = build_order_blocks(m15, structure, cfg(), AS_OF)
    gap = FairValueGap(
        fvg_id="FVG-TEST",
        symbol=m15[0].symbol,
        timeframe=Timeframe.M15,
        direction=Direction.BULLISH,
        upper=Decimal("1.1150"),
        lower=Decimal("1.1100"),
        formed_index=3,
        formed_time=m15[3].close_time,
        filled=False,
        filled_time=None,
    )
    setup = identify_setup(
        bias, m15, structure, blocks, (gap,), cfg(), AS_OF
    )
    assert setup is not None
    assert setup.fvg_refs == ("FVG-TEST",)


def test_compute_bias_requires_candles() -> None:
    with pytest.raises(ValueError):
        compute_bias([], cfg(), AS_OF)
