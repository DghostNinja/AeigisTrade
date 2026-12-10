from __future__ import annotations

from aeigis.smc import (
    analyze_structure,
    build_order_blocks,
    compute_bias,
    confirm_setup,
    detect_fvgs,
    identify_setup,
)
from tests.unit.smc_fixtures import (
    AS_OF,
    bearish_h4,
    bullish_h4,
    cfg,
    m15_bos,
    m15_lifecycle,
    m5_confirm,
    ranging_h4,
)


def _setup(candles, bias, as_of, **overrides):
    config = cfg(**overrides)
    structure = analyze_structure(candles, config, as_of)
    blocks = build_order_blocks(candles, structure, config, as_of)
    fvgs = detect_fvgs(candles, config, as_of)
    return (
        identify_setup(
            bias, candles, structure, blocks, fvgs, config, as_of
        ),
        blocks,
        config,
    )


def test_valid_m15_setup_records_exact_levels_and_times() -> None:
    m15 = m15_bos()
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    setup, blocks, _ = _setup(m15, bias, AS_OF)
    assert setup is not None and setup.valid
    assert setup.direction.value == "BULLISH"
    assert setup.ob_id == blocks[0].ob_id
    assert str(setup.ob_low) == "1.0990"
    assert str(setup.ob_high) == "1.1060"
    assert setup.bos_break_time == m15[3].close_time
    assert setup.created_at == m15[3].close_time
    assert setup.valid_until > setup.created_at


def test_no_setup_without_bias_or_alignment() -> None:
    neutral = compute_bias(ranging_h4(), cfg(), AS_OF)
    setup, _, _ = _setup(m15_bos(), neutral, AS_OF)
    assert setup is None

    bearish = compute_bias(bearish_h4(), cfg(), AS_OF)
    setup, _, _ = _setup(m15_bos(), bearish, AS_OF)
    assert setup is None


def test_no_setup_without_order_block() -> None:
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    setup, _, _ = _setup(
        m15_bos(), bias, AS_OF, displacement_threshold=100.0
    )
    assert setup is None


def test_setup_is_marked_invalid_after_ob_invalidation() -> None:
    m15 = m15_lifecycle()
    as_of = m15[6].close_time
    bias = compute_bias(bullish_h4(), cfg(), as_of)
    setup, _, _ = _setup(m15, bias, as_of)
    assert setup is not None
    assert setup.valid is False
    assert setup.ob_status.value == "INVALIDATED"


def test_full_m5_confirmation() -> None:
    m15 = m15_bos()
    m5 = m5_confirm()
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    setup, blocks, config = _setup(m15, bias, AS_OF)
    result = confirm_setup(
        setup, blocks[0], m5, m15, config, AS_OF
    )
    assert result.reached_zone is True
    assert result.rejection_ok is True
    assert result.setup_still_valid is True
    assert result.entry_confirmed is True
    assert result.zone_touch_time == m5[1].close_time
    assert result.rejection_time == m5[3].close_time


def test_touch_alone_is_not_an_entry() -> None:
    m15 = m15_bos()
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    setup, blocks, config = _setup(m15, bias, AS_OF)
    result = confirm_setup(setup, blocks[0], m5_confirm()[:2], m15, config, AS_OF)
    assert result.reached_zone is True
    assert result.rejection_ok is False
    assert result.entry_confirmed is False
    assert any("touch alone" in reason for reason in result.reasons)


def test_no_zone_reach_is_not_an_entry() -> None:
    m15 = m15_bos()
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    setup, blocks, config = _setup(m15, bias, AS_OF)
    result = confirm_setup(setup, blocks[0], m5_confirm()[:1], m15, config, AS_OF)
    assert result.reached_zone is False
    assert result.entry_confirmed is False


def test_invalidated_setup_blocks_confirmation() -> None:
    m15 = m15_lifecycle()
    as_of = m15[6].close_time
    bias = compute_bias(bullish_h4(), cfg(), as_of)
    setup, blocks, config = _setup(m15, bias, as_of)
    result = confirm_setup(
        setup, blocks[0], m5_confirm(), m15, config, as_of
    )
    assert result.setup_still_valid is False
    assert result.entry_confirmed is False


def test_spread_and_volatility_gates_block_entry() -> None:
    m15 = m15_bos()
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    setup, blocks, config = _setup(m15, bias, AS_OF)

    spread = confirm_setup(
        setup, blocks[0], m5_confirm(), m15, config, AS_OF, spread_ok=False
    )
    assert spread.spread_ok is False
    assert spread.entry_confirmed is False

    tight_config = cfg(max_volatility_multiple=0.0001)
    setup2, blocks2, _ = _setup(m15, bias, AS_OF, max_volatility_multiple=0.0001)
    volatility = confirm_setup(
        setup2, blocks2[0], m5_confirm(), m15, tight_config, AS_OF
    )
    assert volatility.volatility_ok is False
    assert volatility.entry_confirmed is False


def test_optional_micro_bos_requirement() -> None:
    m15 = m15_bos()
    bias = compute_bias(bullish_h4(), cfg(), AS_OF)
    setup, blocks, _ = _setup(m15, bias, AS_OF, require_micro_bos=True)
    strict_config = cfg(require_micro_bos=True)
    result = confirm_setup(
        setup, blocks[0], m5_confirm(), m15, strict_config, AS_OF
    )
    assert result.micro_bos_required is True
    assert result.micro_bos_ref is None
    assert result.entry_confirmed is False
