"""Order-block identification and forward-only lifecycle tracking.

An order block is the last opposing candle before the displacement leg that
caused a BOS (or, optionally, CHoCH). Its lifecycle is recomputed from the
closed candles that follow the originating break, so it can never be updated
from an unconfirmed bar:

    FRESH -> PARTIALLY_MITIGATED -> FULLY_MITIGATED -> INVALIDATED

``INVALIDATED`` is reached when a candle *closes* beyond the far edge of the
zone; a wick through the zone with a close back inside counts as full
mitigation, not invalidation. The candle field used to measure penetration is
configurable (``MitigationRule``).
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import (
    Direction,
    MitigationRule,
    OBDefinition,
    OBStatus,
    StructureKind,
)
from aeigis.smc.models import OrderBlock, StructureEvent, StructureResult
from aeigis.smc.utils import average_range, clamp, closed_candles


def _ob_bounds(candle: Candle, definition: OBDefinition) -> tuple[Decimal, Decimal]:
    if definition is OBDefinition.BODY:
        return min(candle.open, candle.close), max(candle.open, candle.close)
    return candle.low, candle.high


def _directional_body(candle: Candle, direction: Direction) -> Decimal:
    if direction is Direction.BULLISH:
        return candle.close - candle.open
    return candle.open - candle.close


def _apply_lifecycle(
    ob: OrderBlock, closed: Sequence[Candle], config: SMCConfig, as_of: datetime
) -> OrderBlock:
    depth = float(ob.high - ob.low)
    if depth <= 0.0:
        return replace(ob, status=OBStatus.INVALIDATED, invalidated_time=as_of)

    status = OBStatus.FRESH
    penetration = 0.0
    mitigation: list[datetime] = []
    full_time: Optional[datetime] = None
    invalid_time: Optional[datetime] = None
    tested_count = 0
    prev_penetrating = False

    for candle in closed[ob.origin_break_index + 1 :]:
        if candle.close_time > as_of:
            break
        if ob.direction is Direction.BULLISH:
            reference = (
                candle.low
                if config.mitigation_rule is MitigationRule.WICK
                else candle.close
            )
            close_beyond = candle.close < ob.low
            penetration_now = clamp(
                (float(ob.high) - float(min(reference, ob.high))) / depth, 0.0, 1.0
            )
        else:
            reference = (
                candle.high
                if config.mitigation_rule is MitigationRule.WICK
                else candle.close
            )
            close_beyond = candle.close > ob.high
            penetration_now = clamp(
                (float(max(reference, ob.low)) - float(ob.low)) / depth, 0.0, 1.0
            )

        if penetration_now > 0.0 and not prev_penetrating:
            tested_count += 1
        prev_penetrating = penetration_now > 0.0

        if close_beyond:
            status = OBStatus.INVALIDATED
            invalid_time = candle.close_time
            mitigation.append(candle.close_time)
            break

        penetration = max(penetration, penetration_now)
        if penetration_now > 0.0 and status is OBStatus.FRESH:
            status = OBStatus.PARTIALLY_MITIGATED
            mitigation.append(candle.close_time)
        if penetration_now >= 1.0 and status is OBStatus.PARTIALLY_MITIGATED:
            status = OBStatus.FULLY_MITIGATED
            full_time = candle.close_time
            mitigation.append(candle.close_time)

    age_bars = max(0, len(closed) - 1 - ob.origin_break_index)
    return replace(
        ob,
        status=status,
        mitigation_times=tuple(mitigation),
        penetration=penetration,
        fully_mitigated_time=full_time,
        invalidated_time=invalid_time,
        age_bars=age_bars,
        is_stale=age_bars > config.ob_max_age_bars,
        tested_count=tested_count,
    )


def update_ob_lifecycle(
    ob: OrderBlock, candles: Sequence[Candle], config: SMCConfig, as_of: datetime
) -> OrderBlock:
    closed = closed_candles(candles, as_of)
    return _apply_lifecycle(ob, closed, config, as_of)


def _build_for_event(
    closed: Sequence[Candle], event: StructureEvent, config: SMCConfig
) -> Optional[OrderBlock]:
    k = event.break_index
    if k <= 0 or k >= len(closed):
        return None

    ob_index: Optional[int] = None
    lower_bound = max(0, k - config.ob_search_lookback)
    for m in range(k - 1, lower_bound - 1, -1):
        candle = closed[m]
        opposing = (
            candle.close < candle.open
            if event.direction is Direction.BULLISH
            else candle.close > candle.open
        )
        if opposing:
            ob_index = m
            break
    if ob_index is None:
        return None

    reference = list(closed[max(0, k - config.displacement_lookback) : k])
    if not reference:
        reference = [closed[ob_index]]
    avg_range = average_range(reference)
    if avg_range <= 0:
        return None

    max_body = max(
        _directional_body(closed[m], event.direction)
        for m in range(ob_index, k + 1)
    )
    if max_body <= 0:
        return None
    ratio = float(max_body) / float(avg_range)
    if ratio < config.displacement_threshold:
        return None

    candle = closed[ob_index]
    low, high = _ob_bounds(candle, config.ob_definition)
    if high <= low:
        return None

    ob = OrderBlock(
        ob_id=(
            f"OB:{candle.symbol}:{candle.timeframe.value}:"
            f"{event.direction.value}:{event.break_index}:{ob_index}"
        ),
        symbol=candle.symbol,
        timeframe=candle.timeframe,
        direction=event.direction,
        high=high,
        low=low,
        origin_event_id=event.event_id,
        origin_event_kind=event.kind,
        origin_break_index=k,
        formed_index=ob_index,
        formed_time=candle.close_time,
        confirmed_time=event.break_time,
        status=OBStatus.FRESH,
        mitigation_times=(),
        penetration=0.0,
        fully_mitigated_time=None,
        invalidated_time=None,
        age_bars=0,
        is_stale=False,
        displacement_body=max_body,
        displacement_avg_range=avg_range,
        displacement_ratio=ratio,
        tested_count=0,
    )
    return ob


def build_order_blocks_from_closed(
    candles: Sequence[Candle],
    structure: StructureResult,
    config: SMCConfig,
    as_of: datetime,
) -> list[OrderBlock]:
    blocks: list[OrderBlock] = []
    for event in structure.events:
        if event.kind is StructureKind.CHOCH and not config.ob_from_choch:
            continue
        ob = _build_for_event(candles, event, config)
        if ob is not None:
            blocks.append(_apply_lifecycle(ob, candles, config, as_of))
    return blocks


def build_order_blocks(
    candles: Sequence[Candle],
    structure: StructureResult,
    config: SMCConfig,
    as_of: datetime,
) -> tuple[OrderBlock, ...]:
    closed = closed_candles(candles, as_of)
    if closed and structure.as_of != as_of:
        raise ValueError("structure and order blocks must share the same as_of")
    return tuple(build_order_blocks_from_closed(closed, structure, config, as_of))
