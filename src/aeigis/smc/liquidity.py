"""Liquidity pools, premium/discount equilibrium and fair value gaps."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import Direction, PremiumDiscount, SwingKind
from aeigis.smc.models import (
    FairValueGap,
    LiquidityContext,
    LiquidityLevel,
    PremiumDiscountZone,
    SwingPoint,
)
from aeigis.smc.utils import closed_candles


def premium_discount_from_closed(
    candles: Sequence[Candle], config: SMCConfig
) -> PremiumDiscountZone:
    window = list(candles[-config.premium_discount_lookback :])
    if not window:
        raise ValueError("premium/discount requires at least one closed candle")
    range_high = max(c.high for c in window)
    range_low = min(c.low for c in window)
    equilibrium = (range_high + range_low) / Decimal("2")
    price = window[-1].close
    if price > equilibrium:
        zone = PremiumDiscount.PREMIUM
    elif price < equilibrium:
        zone = PremiumDiscount.DISCOUNT
    else:
        zone = PremiumDiscount.EQUILIBRIUM
    return PremiumDiscountZone(
        price=price,
        range_high=range_high,
        range_low=range_low,
        equilibrium=equilibrium,
        zone=zone,
    )


def liquidity_context_from(
    swings: Sequence[SwingPoint], price: Decimal
) -> LiquidityContext:
    above: list[LiquidityLevel] = []
    below: list[LiquidityLevel] = []
    for swing in swings:
        level = LiquidityLevel(
            side=swing.kind.value,
            price=swing.price,
            time=swing.time,
            source_index=swing.index,
        )
        if swing.kind is SwingKind.HIGH and swing.price > price:
            above.append(level)
        elif swing.kind is SwingKind.LOW and swing.price < price:
            below.append(level)
    above.sort(key=lambda lvl: (lvl.price, lvl.source_index))
    below.sort(key=lambda lvl: (-lvl.price, lvl.source_index))
    return LiquidityContext(
        price=price,
        buy_side_levels=tuple(above),
        sell_side_levels=tuple(below),
        nearest_above=above[0] if above else None,
        nearest_below=below[0] if below else None,
    )


def detect_fvgs_from_closed(
    candles: Sequence[Candle], config: SMCConfig
) -> list[FairValueGap]:
    window = list(candles[-config.fvg_lookback :])
    offset = len(candles) - len(window)
    gaps: list[FairValueGap] = []
    for i in range(2, len(window)):
        first, third = window[i - 2], window[i]
        direction: Optional[Direction] = None
        lower = upper = Decimal("0")
        if first.high < third.low:
            direction = Direction.BULLISH
            lower, upper = first.high, third.low
        elif first.low > third.high:
            direction = Direction.BEARISH
            lower, upper = third.high, first.low
        if direction is None:
            continue

        filled = False
        filled_time: Optional[datetime] = None
        for later in window[i + 1 :]:
            if direction is Direction.BULLISH and later.low <= lower:
                filled, filled_time = True, later.close_time
                break
            if direction is Direction.BEARISH and later.high >= upper:
                filled, filled_time = True, later.close_time
                break

        formed_index = offset + i
        gaps.append(
            FairValueGap(
                fvg_id=(
                    f"{third.symbol}:{third.timeframe.value}:"
                    f"{direction.value}:{formed_index}"
                ),
                symbol=third.symbol,
                timeframe=third.timeframe,
                direction=direction,
                upper=upper,
                lower=lower,
                formed_index=formed_index,
                formed_time=third.close_time,
                filled=filled,
                filled_time=filled_time,
            )
        )
    return gaps


def detect_fvgs(
    candles: Sequence[Candle], config: SMCConfig, as_of: datetime
) -> tuple[FairValueGap, ...]:
    closed = closed_candles(candles, as_of)
    return tuple(detect_fvgs_from_closed(closed, config))
