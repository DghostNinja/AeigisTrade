"""TCR (Trend Continuation and Reversal) rule checks.

The definitions here are the deterministic implementation of
``docs/TRADER_PLAYBOOK_TCR.md``. Every function is pure and operates only on
already-confirmed swings, closed candles and completed structure events, so the
TCR gates cannot introduce lookahead.

The four independent ideas the playbook keeps separate are kept separate here:

* liquidity sweep (turtle soup of prior external liquidity),
* inducement / IDM (the mitigation block that anchors the entry),
* FVG / imbalance (inside the order block), and
* premium/discount location on the bias timeframe.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig, _parse_window
from aeigis.smc.enums import Direction, PremiumDiscount, StructureKind, SwingKind
from aeigis.smc.models import (
    FairValueGap,
    OrderBlock,
    StructureEvent,
    StructureResult,
    SwingPoint,
)


@dataclass(frozen=True)
class SweepInfo:
    level: Decimal
    swing_time: datetime
    sweep_time: datetime
    sweep_index: int


@dataclass(frozen=True)
class InducementInfo:
    level: Decimal
    time: datetime
    index: int


@dataclass(frozen=True)
class SpdInfo:
    zone: PremiumDiscount
    equilibrium: Decimal
    range_high: Decimal
    range_low: Decimal
    price: Decimal


def local_minute_of_day(moment: datetime, config: SMCConfig) -> int:
    local = moment + timedelta(minutes=config.trade_timezone_offset_minutes)
    return local.hour * 60 + local.minute


def within_trade_window(
    moment: datetime, config: SMCConfig
) -> tuple[bool, str]:
    """Return ``(allowed, reason)`` for the TCR WAT entry windows."""
    if not config.require_trade_window:
        return True, "trade window filter disabled"
    minute = local_minute_of_day(moment, config)
    local = moment + timedelta(minutes=config.trade_timezone_offset_minutes)
    for window in config.trade_windows:
        start, end = _parse_window(window)
        inside = (
            start <= minute < end
            if start < end
            else (minute >= start or minute < end)
        )
        if inside:
            return (
                True,
                f"{local.strftime('%H:%M')} local is inside window {window}",
            )
    return (
        False,
        f"{local.strftime('%H:%M')} local is outside TCR windows "
        f"{', '.join(config.trade_windows)}",
    )


def premium_discount_ok(
    direction: Direction, zone: PremiumDiscount, config: SMCConfig
) -> bool:
    if not config.require_premium_discount_entry:
        return True
    if direction is Direction.BULLISH:
        return zone is PremiumDiscount.DISCOUNT
    return zone is PremiumDiscount.PREMIUM


def entry_spd(
    candles: Sequence[Candle],
    direction: Direction,
    config: SMCConfig,
) -> tuple[bool, Optional[SpdInfo]]:
    """Entry-time Sell Premium / Buy Discount check on the M5 dealing range.

    The dealing range is the high/low of the last ``spd_lookback`` closed M5
    candles. The current M5 close must sit in discount (below equilibrium) for
    a buy or premium (above equilibrium) for a sell. When the gate is off this
    returns ``(True, None)`` so it never affects the existing profiles.
    """
    if not config.require_spd:
        return True, None
    window = list(candles[-config.spd_lookback :])
    if len(window) < 2:
        return False, None
    range_high = max(candle.high for candle in window)
    range_low = min(candle.low for candle in window)
    equilibrium = (range_high + range_low) / Decimal("2")
    price = window[-1].close
    if price > equilibrium:
        zone = PremiumDiscount.PREMIUM
    elif price < equilibrium:
        zone = PremiumDiscount.DISCOUNT
    else:
        zone = PremiumDiscount.EQUILIBRIUM
    allowed = (
        direction is Direction.BULLISH and zone is PremiumDiscount.DISCOUNT
    ) or (
        direction is Direction.BEARISH and zone is PremiumDiscount.PREMIUM
    )
    return allowed, SpdInfo(
        zone=zone,
        equilibrium=equilibrium,
        range_high=range_high,
        range_low=range_low,
        price=price,
    )


def find_liquidity_sweep(
    candles: Sequence,
    swings: Sequence[SwingPoint],
    direction: Direction,
    break_index: int,
    config: SMCConfig,
) -> Optional[SweepInfo]:
    """Detect a turtle-soup sweep of prior swing liquidity before the BOS.

    A long needs a prior swing low taken out and reclaimed (``low`` below the
    level, ``close`` back above it). A short needs a prior swing high swept and
    rejected. Only swings confirmed before the break are eligible.
    """
    if not config.require_liquidity_sweep:
        return None
    wanted = SwingKind.LOW if direction is Direction.BULLISH else SwingKind.HIGH
    start = max(0, break_index - config.liquidity_sweep_lookback)
    best: Optional[SweepInfo] = None
    for swing in swings:
        if swing.kind is not wanted:
            continue
        if swing.index < start or swing.index >= break_index:
            continue
        if swing.confirm_index >= break_index:
            continue
        for index in range(max(swing.index + 1, start), break_index + 1):
            candle = candles[index]
            if direction is Direction.BULLISH:
                swept = candle.low < swing.price and candle.close > swing.price
            else:
                swept = candle.high > swing.price and candle.close < swing.price
            if swept:
                best = SweepInfo(
                    level=swing.price,
                    swing_time=swing.time,
                    sweep_time=candle.close_time,
                    sweep_index=index,
                )
                break
    return best


def find_inducement(
    swings: Sequence[SwingPoint],
    direction: Direction,
    ob: OrderBlock,
    event: StructureEvent,
    config: SMCConfig,
) -> Optional[InducementInfo]:
    """Locate the IDM (mitigation block) that precedes the entry BOS.

    For a long the inducement is the most recent minor swing high between the
    order block and the break that the impulse mitigated; for a short it is the
    most recent minor swing low. The level is exposed on the setup so the entry
    can be anchored to the IDM rather than to the first reversal BOS.
    """
    if not (config.require_inducement or config.require_idm):
        return None
    want = SwingKind.HIGH if direction is Direction.BULLISH else SwingKind.LOW
    lower = max(ob.formed_index + 1, event.break_index - config.inducement_lookback)
    best: Optional[InducementInfo] = None
    for swing in swings:
        if swing.kind is not want:
            continue
        if swing.index < lower or swing.index >= event.break_index:
            continue
        if direction is Direction.BULLISH:
            if not (ob.high < swing.price < event.break_close):
                continue
        else:
            if not (event.break_close < swing.price < ob.low):
                continue
        best = InducementInfo(
            level=swing.price, time=swing.time, index=swing.index
        )
    if best is not None:
        return best
    # IFC fallback: the broken structure swing is the last inducement anchor
    # when the displacement leg printed no separately confirmed minor swing.
    reference = event.reference_swing
    if reference.kind is want:
        if direction is Direction.BULLISH and (
            ob.high < reference.price < event.break_close
        ):
            return InducementInfo(
                level=reference.price,
                time=reference.time,
                index=reference.index,
            )
        if direction is Direction.BEARISH and (
            event.break_close < reference.price < ob.low
        ):
            return InducementInfo(
                level=reference.price,
                time=reference.time,
                index=reference.index,
            )
    return None


def ob_contains_fvg(
    ob: OrderBlock,
    fair_value_gaps: Sequence[FairValueGap],
    direction: Direction,
) -> tuple[bool, tuple[str, ...]]:
    """Return whether an unfilled aligned FVG overlaps the order block."""
    refs: list[str] = []
    for gap in fair_value_gaps:
        if gap.direction is not direction or gap.filled:
            continue
        if gap.lower <= ob.high and gap.upper >= ob.low:
            refs.append(gap.fvg_id)
    return bool(refs), tuple(refs)


def next_zone_clearance(
    direction: Direction,
    entry: Decimal,
    stop: Decimal,
    target: Decimal,
    swings: Sequence[SwingPoint],
    config: SMCConfig,
    mitigated_at: Optional[Decimal] = None,
) -> tuple[bool, Optional[Decimal]]:
    """Reject a setup whose target runs into opposing liquidity too soon.

    Opposing liquidity between entry and target must be at least
    ``min_target_clearance`` R away from the target. That keeps clean room to
    the 1:3 objective instead of stopping at the next pool just before TP.
    """
    if config.min_target_clearance <= 0.0:
        return True, None
    risk = abs(entry - stop)
    if risk <= 0:
        return False, None
    clearance = Decimal(str(config.min_target_clearance)) * risk
    levels: list[Decimal] = []
    if direction is Direction.BULLISH:
        floor = mitigated_at if mitigated_at is not None else entry
        for swing in swings:
            if (
                swing.kind is SwingKind.HIGH
                and max(entry, floor) < swing.price < target
            ):
                levels.append(swing.price)
    else:
        ceiling = mitigated_at if mitigated_at is not None else entry
        for swing in swings:
            if (
                swing.kind is SwingKind.LOW
                and target < swing.price < min(entry, ceiling)
            ):
                levels.append(swing.price)
    if not levels:
        return True, None
    # The "next zone" is the nearest unpriced opposing pool after the break.
    nearest = min(levels) if direction is Direction.BULLISH else max(levels)
    if abs(target - nearest) < clearance:
        return False, nearest
    return True, None


def continuation_ok(
    structure: StructureResult,
    event: StructureEvent,
    direction: Direction,
    inducement_found: bool,
    config: SMCConfig,
) -> bool:
    """Prefer continuation over the first reversal out of a mitigation block."""
    if not config.continuation_preference:
        return True
    if inducement_found:
        return True
    prior_same_direction = any(
        other.direction is direction
        and other.break_index < event.break_index
        and other.kind is StructureKind.BOS
        for other in structure.events
    )
    return prior_same_direction


def target_levels(
    direction: Direction,
    entry: Decimal,
    stop: Decimal,
    config: SMCConfig,
) -> tuple[Decimal, Decimal, Decimal]:
    """Return ``(entry_reference, risk_distance, target)`` for a setup."""
    risk = abs(entry - stop)
    multiple = Decimal(str(config.target_r_multiple))
    target = (
        entry + multiple * risk
        if direction is Direction.BULLISH
        else entry - multiple * risk
    )
    return entry, risk, target
