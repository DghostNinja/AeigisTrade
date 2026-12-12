"""Deterministic TCR gates, preset and fully-qualified setup fixtures.

No network is used. Every scenario starts from the same hand-built candle
geometry and then changes exactly one input so the blocking reason is isolated.
"""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from aeigis.smc import (
    SMCPresets,
    analyze,
    analyze_structure,
    build_order_blocks,
    canonical_json,
    compute_bias,
    detect_fvgs,
    find_inducement,
    find_liquidity_sweep,
    identify_setup,
    next_zone_clearance,
    ob_contains_fvg,
    stable_hash,
    within_trade_window,
)
from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.proposals import build_proposal
from aeigis.contracts.enums import Venue
from aeigis.smc.enums import Direction, PremiumDiscount, SwingKind
from aeigis.smc.utils import closed_candles
from aeigis.smc.models import SwingPoint
from tests.unit.smc_fixtures import (
    TCR_M15_AS_OF,
    TCR_M5_AS_OF,
    tcr_h4_discount,
    tcr_m15_bos,
    tcr_m5_confirm,
)


def _config(**overrides):
    return SMCPresets.tcr(swing_lookback=1, **overrides)


def _parts(as_of=TCR_M15_AS_OF):
    candles = tcr_m15_bos()
    config = _config()
    bias = compute_bias(tcr_h4_discount(), config, as_of)
    structure = analyze_structure(candles, config, as_of)
    blocks = build_order_blocks(candles, structure, config, as_of)
    fvgs = detect_fvgs(candles, config, as_of)
    return candles, config, bias, structure, blocks, fvgs


def _setup(as_of=TCR_M15_AS_OF):
    candles, config, bias, structure, blocks, fvgs = _parts(as_of)
    return identify_setup(
        bias, candles, structure, blocks, fvgs, config, as_of
    ), (candles, config, bias, structure, blocks, fvgs)


def test_tcr_preset_applies_playbook_defaults() -> None:
    config = SMCPresets.tcr()
    assert config.require_liquidity_sweep is True
    assert config.require_inducement is True
    assert config.require_fvg_in_ob is True
    assert config.require_premium_discount_entry is True
    assert config.require_trade_window is True
    assert config.trade_windows == ("08:00-10:00", "13:00-15:00")
    assert config.trade_timezone_offset_minutes == 60
    assert config.target_r_multiple == 3.0
    assert config.min_target_clearance == 0.5
    assert config.ob_max_tests == 2
    assert config.continuation_preference is True


def test_fully_qualified_tcr_setup_is_valid_and_confirmed() -> None:
    bundle = analyze(
        "EUR/USD",
        tcr_h4_discount(),
        tcr_m15_bos(),
        tcr_m5_confirm(),
        _config(),
        as_of=TCR_M5_AS_OF,
        spread_ok=True,
    )
    setup = bundle.setup
    assert setup is not None and setup.valid
    assert setup.no_trade_reason is None
    assert setup.liquidity_sweep is True
    assert setup.swept_level == Decimal("1.0950")
    assert setup.inducement_found is True
    assert setup.idm_level == Decimal("1.1220")
    assert setup.ob_has_fvg is True
    assert setup.premium_discount_ok is True
    assert setup.trade_window_ok is True
    assert setup.continuation_ok is True
    assert setup.next_zone_clear is True
    assert setup.target_r_multiple == 3.0
    assert setup.target_price == Decimal("1.14600")
    assert bundle.confirmation is not None
    assert bundle.confirmation.entry_confirmed is True


def test_each_tcr_gate_blocks_with_a_clear_reason() -> None:
    setup, (candles, config, bias, structure, blocks, fvgs) = _setup()
    assert setup is not None and setup.valid

    no_lows = replace(
        structure,
        swings=tuple(s for s in structure.swings if s.kind is not SwingKind.LOW),
    )
    sweep = identify_setup(
        bias, candles, no_lows, blocks, fvgs, config, TCR_M15_AS_OF
    )
    assert sweep is not None and not sweep.valid
    assert "liquidity sweep" in sweep.no_trade_reason

    no_highs = tuple(
        s for s in structure.swings if s.kind is not SwingKind.HIGH
    )
    last_event = structure.events[-1]
    broken_reference = replace(
        last_event,
        reference_swing=replace(
            last_event.reference_swing,
            kind=SwingKind.LOW,
            price=Decimal("1.0800"),
        ),
    )
    no_idm = replace(
        structure,
        swings=no_highs,
        events=structure.events[:-1] + (broken_reference,),
    )
    idm = identify_setup(
        bias, candles, no_idm, blocks, fvgs, config, TCR_M15_AS_OF
    )
    assert idm is not None and not idm.valid
    assert "inducement" in idm.no_trade_reason

    no_fvg = identify_setup(
        bias, candles, structure, blocks, (), config, TCR_M15_AS_OF
    )
    assert no_fvg is not None and not no_fvg.valid
    assert "FVG/imbalance" in no_fvg.no_trade_reason

    premium = replace(
        bias,
        premium_discount=replace(
            bias.premium_discount, zone=PremiumDiscount.PREMIUM
        ),
    )
    spd = identify_setup(
        premium, candles, structure, blocks, fvgs, config, TCR_M15_AS_OF
    )
    assert spd is not None and not spd.valid
    assert "requires H4 discount" in spd.no_trade_reason

    outside = TCR_M15_AS_OF.replace(hour=18)
    window = identify_setup(
        bias, candles, structure, blocks, fvgs, config, outside
    )
    assert window is not None and not window.valid
    assert "outside trading window" in window.no_trade_reason


def test_ob_test_count_and_next_zone_gates_block() -> None:
    setup, (candles, config, bias, structure, blocks, fvgs) = _setup()
    assert setup is not None and setup.valid
    ob = next(block for block in blocks if block.ob_id == setup.ob_id)

    tested = (replace(ob, tested_count=config.ob_max_tests + 1),)
    overtested = identify_setup(
        bias, candles, structure, tested, fvgs, config, TCR_M15_AS_OF
    )
    assert overtested is not None and not overtested.valid
    assert "tested" in overtested.no_trade_reason

    blocking = SwingPoint(
        symbol=structure.symbol,
        timeframe=structure.timeframe,
        index=5,
        price=Decimal("1.1440"),
        time=structure.swings[0].time,
        kind=SwingKind.HIGH,
        strength=0.0,
        confirm_index=6,
        confirmed_time=structure.swings[0].confirmed_time,
    )
    crowded = replace(structure, swings=structure.swings + (blocking,))
    room = identify_setup(
        bias, candles, crowded, blocks, fvgs, config, TCR_M15_AS_OF
    )
    assert room is not None and not room.valid
    assert "clean room" in room.no_trade_reason


def test_window_and_detection_helpers() -> None:
    config = _config()
    inside, _ = within_trade_window(TCR_M15_AS_OF, config)
    assert inside is True
    outside, reason = within_trade_window(
        TCR_M15_AS_OF.replace(hour=18), config
    )
    assert outside is False and "outside TCR windows" in reason

    candles, _, _, structure, blocks, fvgs = _parts()
    event = structure.events[-1]
    ob = next(block for block in blocks if block.origin_event_id == event.event_id)
    sweep = find_liquidity_sweep(
        candles, structure.swings, Direction.BULLISH, event.break_index, config
    )
    assert sweep is not None and sweep.level == Decimal("1.0950")
    idm = find_inducement(
        structure.swings, Direction.BULLISH, ob, event, config
    )
    assert idm is not None and idm.level == Decimal("1.1220")
    has_fvg, refs = ob_contains_fvg(ob, fvgs, Direction.BULLISH)
    assert has_fvg is True and refs
    clear, level = next_zone_clearance(
        Direction.BULLISH,
        ob.high,
        ob.low,
        ob.high + Decimal("0.042"),
        structure.swings,
        config,
    )
    assert clear is True and level is None


def test_tcr_backtest_config_and_proposal_target_are_one_to_three() -> None:
    config = BacktestConfig.tcr(smc=_config())
    assert config.execution.reward_multiple == Decimal("3.0")
    assert config.risk.risk_per_trade_pct == Decimal("1.5")
    bundle = analyze(
        "EUR/USD",
        tcr_h4_discount(),
        tcr_m15_bos(),
        tcr_m5_confirm(),
        config.smc,
        as_of=TCR_M5_AS_OF,
        spread_ok=True,
    )
    proposal = build_proposal(
        bundle,
        closed_candles(tcr_m5_confirm(), TCR_M5_AS_OF),
        config,
        venue=Venue.OANDA,
    )
    assert proposal is not None
    reward = proposal.take_profit - proposal.entry_price
    risk = proposal.entry_price - proposal.stop_loss
    assert reward == risk * Decimal("3")


def test_tcr_bundle_is_deterministic() -> None:
    first = analyze(
        "EUR/USD",
        tcr_h4_discount(),
        tcr_m15_bos(),
        tcr_m5_confirm(),
        _config(),
        as_of=TCR_M5_AS_OF,
        spread_ok=True,
    )
    second = analyze(
        "EUR/USD",
        tcr_h4_discount(),
        tcr_m15_bos(),
        tcr_m5_confirm(),
        _config(),
        as_of=TCR_M5_AS_OF,
        spread_ok=True,
    )
    assert canonical_json(first) == canonical_json(second)
    assert stable_hash(first) == stable_hash(second)
