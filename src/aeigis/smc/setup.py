"""M15 setup identification: BOS aligned with H4 bias + originating order block."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional, Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import Bias, Direction, OBStatus, StructureKind
from aeigis.smc.models import (
    BiasResult,
    FairValueGap,
    OrderBlock,
    SetupCandidate,
    StructureResult,
)
from aeigis.smc.utils import closed_candles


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

    closed_candles(candles, as_of)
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
        f"(status {ob.status.value}, age {ob.age_bars} bars)",
        f"Displacement body/avg-range ratio {ob.displacement_ratio:.4f} "
        f"(threshold {config.displacement_threshold})",
        f"Price is in {bias.premium_discount.zone.value} half on H4",
    ]
    invalid_reasons: list[str] = []
    if ob.status not in (OBStatus.FRESH, OBStatus.PARTIALLY_MITIGATED):
        invalid_reasons.append(f"order block is {ob.status.value}")
    if ob.is_stale:
        invalid_reasons.append(f"order block older than {config.ob_max_age_bars} bars")
    if as_of > valid_until:
        invalid_reasons.append("setup ttl expired")
    valid = not invalid_reasons
    reasons.extend(invalid_reasons)

    direction_gaps = [
        gap
        for gap in fair_value_gaps
        if gap.direction is direction and not gap.filled
    ]
    fvg_refs = tuple(gap.fvg_id for gap in direction_gaps[-3:])
    if fvg_refs:
        reasons.append(f"{len(fvg_refs)} unfilled aligned fair value gap reference(s)")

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
    )
