"""M15 setup identification: BOS aligned with H4 bias + originating order block.

The selection rules follow ``docs/TRADER_PLAYBOOK_TCR.md``: a valid setup needs
a liquidity sweep before the BOS, an inducement (IDM) preceding entry, an
unmitigated order block that contains an FVG, the correct H4 premium/discount
half, the entry time window, clean room to the 1:3 target and an order block
that has not been tested more than the configured limit. Missing any required
condition keeps the candidate but marks it invalid with an explicit NO_TRADE
reason.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import (
    Bias,
    Direction,
    OBStatus,
    PremiumDiscount,
    StructureKind,
)
from aeigis.smc.models import (
    BiasResult,
    FairValueGap,
    OrderBlock,
    SetupCandidate,
    StructureResult,
)
from aeigis.smc.tcr import (
    continuation_ok,
    find_inducement,
    find_liquidity_sweep,
    next_zone_clearance,
    ob_contains_fvg,
    target_levels,
    within_trade_window,
)
from aeigis.smc.utils import closed_candles


def _zone_matches(direction: Direction, zone: PremiumDiscount) -> bool:
    if direction is Direction.BULLISH:
        return zone is PremiumDiscount.DISCOUNT
    return zone is PremiumDiscount.PREMIUM


def identify_setup(
    bias: BiasResult,
    candles: Sequence[Candle],
    structure: StructureResult,
    order_blocks: Sequence[OrderBlock],
    fair_value_gaps: Sequence[FairValueGap],
    config: SMCConfig,
    as_of: datetime,
) -> Optional[SetupCandidate]:
    if bias.bias is Bias.NEUTRAL:
        return None

    closed = closed_candles(candles, as_of)
    direction = Direction(bias.bias.value)
    aligned = [
        event
        for event in structure.events
        if event.direction is direction and event.kind is StructureKind.BOS
    ]
    if not aligned:
        return None
    event = aligned[-1]

    matching = [
        ob
        for ob in order_blocks
        if ob.origin_event_id == event.event_id and ob.direction is direction
    ]
    if not matching:
        return None
    ob = matching[-1]

    valid_until = event.break_time + timedelta(
        seconds=event.timeframe.seconds * config.setup_ttl_bars
    )
    reasons: list[str] = [
        f"H4 bias {bias.bias.value} aligned with M15 {event.kind.value} "
        f"{direction.value} at {event.break_time.isoformat()}",
        f"Order block {ob.ob_id} bounds {ob.low}-{ob.high} "
        f"(status {ob.status.value}, age {ob.age_bars} bars, "
        f"tested {ob.tested_count} time(s))",
        f"Displacement body/avg-range ratio {ob.displacement_ratio:.4f} "
        f"(threshold {config.displacement_threshold})",
        f"Price is in {bias.premium_discount.zone.value} half on H4",
    ]
    invalid_reasons: list[str] = []
    if ob.status not in (OBStatus.FRESH, OBStatus.PARTIALLY_MITIGATED):
        invalid_reasons.append(f"order block is {ob.status.value}")
    if ob.is_stale:
        invalid_reasons.append(f"order block older than {config.ob_max_age_bars} bars")
    if ob.tested_count > config.ob_max_tests:
        invalid_reasons.append(
            f"order block tested {ob.tested_count} times, limit "
            f"{config.ob_max_tests}"
        )
    if config.min_displacement_boost > 0.0:
        required = config.displacement_threshold + config.min_displacement_boost
        if ob.displacement_ratio < required:
            invalid_reasons.append(
                f"displacement ratio {ob.displacement_ratio:.4f} below boosted "
                f"threshold {required:g}"
            )
    if as_of > valid_until:
        invalid_reasons.append("setup ttl expired")

    sweep = find_liquidity_sweep(
        closed, structure.swings, direction, event.break_index, config
    )
    inducement = find_inducement(
        structure.swings, direction, ob, event, config
    )
    has_fvg, overlap_refs = ob_contains_fvg(ob, fair_value_gaps, direction)
    zone_ok = _zone_matches(direction, bias.premium_discount.zone)
    window_ok, window_reason = within_trade_window(as_of, config)
    continuation = continuation_ok(
        structure, event, direction, inducement is not None, config
    )

    if direction is Direction.BULLISH:
        entry_ref = ob.high
        stop_ref = ob.low
    else:
        entry_ref = ob.low
        stop_ref = ob.high
    _, risk, target = target_levels(direction, entry_ref, stop_ref, config)
    room_ok, blocking_level = next_zone_clearance(
        direction,
        entry_ref,
        stop_ref,
        target,
        structure.swings,
        config,
        mitigated_at=event.break_close,
    )

    if config.require_liquidity_sweep:
        if sweep is not None:
            reasons.append(
                f"Liquidity sweep of {sweep.level} at "
                f"{sweep.sweep_time.isoformat()}"
            )
        else:
            invalid_reasons.append(
                "no liquidity sweep of prior swing "
                f"{'low' if direction is Direction.BULLISH else 'high'} "
                "before the BOS"
            )
    elif sweep is not None:
        reasons.append(f"Liquidity sweep of {sweep.level} (not required)")

    if config.require_inducement or config.require_idm:
        if inducement is not None:
            reasons.append(
                f"Inducement/IDM at {inducement.level} "
                f"({inducement.time.isoformat()})"
            )
        else:
            invalid_reasons.append(
                "no inducement (IDM/mitigation block) preceding the entry"
            )
    elif inducement is not None:
        reasons.append(f"Inducement/IDM at {inducement.level} (not required)")

    if (
        config.fvg_or_premium
        and config.require_fvg_in_ob
        and config.require_premium_discount_entry
    ):
        edges = []
        if has_fvg:
            edges.append(f"FVG in order block ({', '.join(overlap_refs)})")
        if zone_ok:
            edges.append(
                f"entry in H4 {'discount' if direction is Direction.BULLISH else 'premium'} half"
            )
        if edges:
            reasons.append("Quality confluence: " + "; ".join(edges))
        else:
            invalid_reasons.append(
                "no quality confluence: order block lacks an unfilled FVG and "
                "entry is on the wrong premium/discount half"
            )
    else:
        if config.require_fvg_in_ob:
            if has_fvg:
                reasons.append(
                    f"Order block contains unfilled FVG/imbalance "
                    f"({', '.join(overlap_refs)})"
                )
            else:
                invalid_reasons.append(
                    "order block does not contain an unfilled FVG/imbalance"
                )
        elif has_fvg:
            reasons.append("Order block contains an FVG (not required)")

        if config.require_premium_discount_entry:
            if zone_ok:
                reasons.append(
                    f"Entry is in the required H4 "
                    f"{'discount' if direction is Direction.BULLISH else 'premium'} half"
                )
            else:
                invalid_reasons.append(
                    f"{direction.value.lower()} entry requires H4 "
                    f"{'discount' if direction is Direction.BULLISH else 'premium'} "
                    f"but price is {bias.premium_discount.zone.value.lower()}"
                )

    if config.require_trade_window:
        if window_ok:
            reasons.append(window_reason)
        else:
            invalid_reasons.append(f"outside trading window: {window_reason}")

    if config.continuation_preference and not continuation:
        invalid_reasons.append(
            "first BOS reversal from a mitigation block; wait for the "
            "IFC/IDM continuation"
        )
    elif continuation and config.continuation_preference:
        reasons.append("Continuation preferred and confirmed by IDM")

    if not room_ok:
        invalid_reasons.append(
            f"opposing liquidity {blocking_level} leaves less than "
            f"{config.min_target_clearance}R clean room to target {target}"
        )
    else:
        reasons.append(
            f"Clean room to 1:{config.target_r_multiple:g} target at {target}"
        )

    valid = not invalid_reasons
    reasons.extend(invalid_reasons)

    direction_gaps = [
        gap
        for gap in fair_value_gaps
        if gap.direction is direction and not gap.filled
    ]
    fvg_refs = overlap_refs or tuple(gap.fvg_id for gap in direction_gaps[-3:])
    if fvg_refs and not overlap_refs:
        reasons.append(f"{len(fvg_refs)} unfilled aligned FVG reference(s)")

    liquidity_notes: list[str] = []
    if bias.liquidity.nearest_above is not None:
        liquidity_notes.append(
            f"buy-side liquidity {bias.liquidity.nearest_above.price}"
        )
    if bias.liquidity.nearest_below is not None:
        liquidity_notes.append(
            f"sell-side liquidity {bias.liquidity.nearest_below.price}"
        )

    return SetupCandidate(
        setup_id=(
            f"SETUP:{event.symbol}:{event.timeframe.value}:"
            f"{event.event_id}:{ob.ob_id}"
        ),
        symbol=event.symbol,
        timeframe=event.timeframe,
        direction=direction,
        bias=bias.bias,
        bos_event_id=event.event_id,
        bos_break_time=event.break_time,
        bos_break_close=event.break_close,
        bos_reference_price=event.reference_price,
        ob_id=ob.ob_id,
        ob_low=ob.low,
        ob_high=ob.high,
        ob_status=ob.status,
        ob_formed_time=ob.formed_time,
        displacement_time=event.break_time,
        fvg_refs=fvg_refs,
        liquidity_notes=tuple(liquidity_notes),
        reasons=tuple(reasons),
        created_at=event.break_time,
        valid_until=valid_until,
        valid=valid,
        liquidity_sweep=sweep is not None,
        swept_level=sweep.level if sweep is not None else None,
        sweep_time=sweep.sweep_time if sweep is not None else None,
        idm_level=inducement.level if inducement is not None else None,
        inducement_found=inducement is not None,
        ob_has_fvg=has_fvg,
        premium_discount_ok=zone_ok,
        trade_window_ok=window_ok,
        continuation_ok=continuation,
        next_zone_clear=room_ok,
        next_zone_level=blocking_level,
        target_price=target,
        target_r_multiple=float(config.target_r_multiple),
        no_trade_reason=(
            "; ".join(invalid_reasons) if invalid_reasons else None
        ),
    )
