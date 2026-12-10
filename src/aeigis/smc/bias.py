"""H4 directional bias: Bullish / Bearish / Neutral.

Bias is never forced. Neutral is returned when the higher-timeframe structure is
ranging, has too few confirmed swings, or the latest structure event conflicts
with the prevailing swing trend. Premium/discount location and the nearest
liquidity pools are attached as context for the explanation layer.
"""
from __future__ import annotations

from datetime import datetime
from typing import Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import Bias, Trend
from aeigis.smc.liquidity import (
    liquidity_context_from,
    premium_discount_from_closed,
)
from aeigis.smc.models import (
    BiasResult,
    LiquidityContext,
    PremiumDiscountZone,
    StructureResult,
)
from aeigis.smc.structure import detect_structure_from_closed
from aeigis.smc.utils import closed_candles


def classify_bias(
    structure: StructureResult,
    premium_discount: PremiumDiscountZone,
    liquidity: LiquidityContext,
    computed_at: datetime,
) -> BiasResult:
    reasons: list[str] = []
    last_event = structure.last_event

    if structure.trend is Trend.RANGING:
        bias = Bias.NEUTRAL
        reasons.append("H4 structure is ranging (no clean higher-high/higher-low sequence)")
    elif last_event is not None and last_event.direction.value != structure.trend.value:
        bias = Bias.NEUTRAL
        reasons.append(
            f"Latest event {last_event.kind.value} {last_event.direction.value} "
            f"conflicts with swing trend {structure.trend.value}"
        )
    else:
        bias = Bias(structure.trend.value)
        reasons.append(f"H4 swing trend is {structure.trend.value}")
        if last_event is not None:
            reasons.append(
                f"Last confirmed event {last_event.kind.value} "
                f"{last_event.direction.value} at {last_event.break_time.isoformat()}"
            )

    reasons.append(
        f"Price {premium_discount.price} is in {premium_discount.zone.value} "
        f"half (equilibrium {premium_discount.equilibrium}, "
        f"range {premium_discount.range_low}-{premium_discount.range_high})"
    )
    if liquidity.nearest_above is not None:
        reasons.append(
            f"Nearest buy-side liquidity above at {liquidity.nearest_above.price}"
        )
    if liquidity.nearest_below is not None:
        reasons.append(
            f"Nearest sell-side liquidity below at {liquidity.nearest_below.price}"
        )

    return BiasResult(
        symbol=structure.symbol,
        timeframe=structure.timeframe,
        bias=bias,
        trend=structure.trend,
        reasons=tuple(reasons),
        premium_discount=premium_discount,
        liquidity=liquidity,
        structure=structure,
        computed_at=computed_at,
    )


def compute_bias(
    candles: Sequence[Candle], config: SMCConfig, as_of: datetime
) -> BiasResult:
    closed = closed_candles(candles, as_of)
    if not closed:
        raise ValueError("bias requires at least one closed candle")
    structure = detect_structure_from_closed(closed, config, as_of)
    premium_discount = premium_discount_from_closed(closed, config)
    liquidity = liquidity_context_from(structure.swings, closed[-1].close)
    return classify_bias(structure, premium_discount, liquidity, as_of)
