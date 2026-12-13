"""M5 entry confirmation.

A bare zone touch is deliberately *not* an entry. Confirmation requires all of:
zone reach, a rejection/reaction candle, the original setup still being valid,
optional micro-BOS support, and spread/volatility gates.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import Direction, OBStatus
from aeigis.smc.models import Confirmation, OrderBlock, SetupCandidate
from aeigis.smc.order_blocks import update_ob_lifecycle
from aeigis.smc.structure import detect_structure_from_closed
from aeigis.smc.tcr import entry_spd, within_trade_window
from aeigis.smc.utils import average_range_float, closed_candles


def _micro_bos(
    m5_closed: Sequence[Candle],
    direction: Direction,
    after: datetime,
    config: SMCConfig,
    as_of: datetime,
) -> Optional[str]:
    structure = detect_structure_from_closed(m5_closed, config, as_of)
    aligned = [
        event
        for event in structure.events
        if event.direction is direction and event.break_time >= after
    ]
    return aligned[-1].event_id if aligned else None


def _volatility_ok(m5_closed: Sequence[Candle], config: SMCConfig) -> bool:
    if len(m5_closed) < 2:
        return True
    long_window = list(m5_closed[-config.volatility_lookback :])
    short_window = list(m5_closed[-5:])
    long_avg = average_range_float(long_window)
    short_avg = average_range_float(short_window)
    if long_avg <= 0.0:
        return True
    return short_avg <= config.max_volatility_multiple * long_avg


def confirm_setup(
    setup: SetupCandidate,
    ob: OrderBlock,
    m5_candles: Sequence[Candle],
    setup_candles: Sequence[Candle],
    config: SMCConfig,
    as_of: datetime,
    *,
    spread_ok: Optional[bool] = None,
) -> Confirmation:
    reasons: list[str] = []
    rechecked = update_ob_lifecycle(ob, setup_candles, config, as_of)
    setup_still_valid = (
        setup.valid
        and rechecked.status in (OBStatus.FRESH, OBStatus.PARTIALLY_MITIGATED)
        and not rechecked.is_stale
        and as_of <= setup.valid_until
    )
    if not setup_still_valid:
        reasons.append(
            f"setup no longer valid (OB {rechecked.status.value}, stale={rechecked.is_stale})"
        )

    m5_closed = closed_candles(m5_candles, as_of)
    spd_ok, spd = entry_spd(m5_closed, setup.direction, config)
    if config.require_spd:
        required_zone = (
            "discount"
            if setup.direction is Direction.BULLISH
            else "premium"
        )
        if spd is None:
            reasons.append(
                "SPD filter failed: not enough closed M5 candles to build a "
                "dealing range"
            )
        elif spd_ok:
            reasons.append(
                f"SPD {spd.zone.value.lower()} entry ({setup.direction.value.lower()}) "
                f"at {spd.price} versus equilibrium {spd.equilibrium}"
            )
        else:
            reasons.append(
                f"SPD filter: {setup.direction.value.lower()} entry requires M5 "
                f"{required_zone} but price {spd.price} is "
                f"{spd.zone.value.lower()} (equilibrium {spd.equilibrium})"
            )
    window = [c for c in m5_closed if c.open_time >= setup.bos_break_time]
    zone_low = setup.ob_low
    zone_high = setup.ob_high
    if setup.idm_level is not None:
        # Anchor the retest to the IFC/IDM as well as the order block.
        if setup.direction is Direction.BULLISH:
            zone_high = max(zone_high, setup.idm_level)
        else:
            zone_low = min(zone_low, setup.idm_level)
    midpoint: Decimal = (zone_low + zone_high) / Decimal("2")

    touch: Optional[Candle] = None
    touch_index: Optional[int] = None
    for index, candle in enumerate(window):
        if candle.low <= zone_high and candle.high >= zone_low:
            touch = candle
            touch_index = index
            break

    reached_zone = touch is not None
    rejection_time: Optional[datetime] = None
    rejection_ok = False
    if touch_index is not None:
        for candle in window[touch_index:]:
            if setup.direction is Direction.BULLISH:
                directional = candle.close > candle.open and candle.close >= zone_low
                beyond = candle.close >= midpoint
                displacement = touch is not None and candle.close > touch.high
            else:
                directional = candle.close < candle.open and candle.close <= zone_high
                beyond = candle.close <= midpoint
                displacement = touch is not None and candle.close < touch.low
            if config.rejection_close_beyond_midpoint:
                reaction = directional and beyond
            else:
                # Practical confirmation: a directional candle at/inside the
                # zone or a displacement close beyond the touch candle is
                # enough. No perfect rejection candle is required.
                reaction = directional or displacement
            if reaction:
                rejection_ok = True
                rejection_time = candle.close_time
                break

    if not reached_zone:
        reasons.append(
            "M5 price never reached the M15 order block or IDM/IFC anchor"
        )
    elif not rejection_ok:
        reasons.append(
            "M5 touched the zone but produced neither a directional reaction "
            "nor displacement; a touch alone is not an entry"
        )
    elif config.rejection_close_beyond_midpoint:
        reasons.append("M5 rejection/reaction confirmed at the zone")
    else:
        reasons.append("M5 directional reaction or displacement confirmed at the zone")

    micro_ref: Optional[str] = None
    if reached_zone and touch is not None:
        micro_ref = _micro_bos(
            m5_closed, setup.direction, touch.close_time, config, as_of
        )
    micro_ok = micro_ref is not None or not config.require_micro_bos
    if config.require_micro_bos:
        reasons.append(
            "micro-BOS confirmed" if micro_ref else "required micro-BOS missing"
        )

    resolved_spread_ok = True if spread_ok is None else bool(spread_ok)
    volatility_ok = _volatility_ok(m5_closed, config)
    if not resolved_spread_ok:
        reasons.append("spread gate failed")
    if not volatility_ok:
        reasons.append("volatility gate failed")

    window_ok, window_reason = within_trade_window(as_of, config)
    if not window_ok:
        reasons.append(f"outside trading window: {window_reason}")
    elif config.require_trade_window:
        reasons.append(window_reason)

    entry_confirmed = (
        reached_zone
        and rejection_ok
        and setup_still_valid
        and resolved_spread_ok
        and volatility_ok
        and micro_ok
        and window_ok
        and spd_ok
    )

    return Confirmation(
        setup_id=setup.setup_id,
        reached_zone=reached_zone,
        zone_touch_time=touch.close_time if touch is not None else None,
        rejection_ok=rejection_ok,
        rejection_time=rejection_time,
        micro_bos_ref=micro_ref,
        micro_bos_required=config.require_micro_bos,
        spread_ok=resolved_spread_ok,
        volatility_ok=volatility_ok,
        setup_still_valid=setup_still_valid,
        entry_confirmed=entry_confirmed,
        evaluated_at=as_of,
        reasons=tuple(reasons),
        trade_window_ok=window_ok,
        spd_ok=spd_ok,
        spd_zone=spd.zone.value if spd is not None else None,
        spd_equilibrium=spd.equilibrium if spd is not None else None,
    )
