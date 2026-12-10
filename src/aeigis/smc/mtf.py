"""Multi-timeframe coordinator: H4 bias -> M15 setup -> M5 confirmation."""
from __future__ import annotations

from datetime import datetime
from typing import Optional, Sequence

from aeigis.contracts.enums import Timeframe
from aeigis.contracts.market import Candle
from aeigis.smc.bias import compute_bias
from aeigis.smc.confirmation import confirm_setup
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import Bias, ConflictKind, Trend
from aeigis.smc.liquidity import detect_fvgs, liquidity_context_from
from aeigis.smc.models import AnalysisBundle, TimeframeConflict
from aeigis.smc.order_blocks import build_order_blocks
from aeigis.smc.setup import identify_setup
from aeigis.smc.structure import analyze_structure
from aeigis.smc.utils import closed_candles

ENGINE_VERSION = "aeigis-smc-1.0"


def _assert_timeframe(candles: Sequence[Candle], expected: Timeframe) -> None:
    for candle in candles:
        if candle.timeframe != expected:
            raise ValueError(
                f"expected {expected.value} candles, got {candle.timeframe.value}"
            )


def _detect_conflicts(
    bias,
    setup,
    confirmation,
    m15_structure,
    m5_candles,
    config: SMCConfig,
    as_of: datetime,
) -> list[TimeframeConflict]:
    conflicts: list[TimeframeConflict] = []
    if bias.bias is not Bias.NEUTRAL and m15_structure.trend is not Trend.RANGING:
        if m15_structure.trend.value != bias.bias.value:
            conflicts.append(
                TimeframeConflict(
                    kind=ConflictKind.BIAS_SETUP_STRUCTURE,
                    detail=(
                        f"H4 bias {bias.bias.value} conflicts with M15 "
                        f"structure trend {m15_structure.trend.value}"
                    ),
                    timeframes=(config.bias_timeframe, config.setup_timeframe),
                )
            )
    if setup is not None and bias.bias is not Bias.NEUTRAL:
        if setup.direction.value != bias.bias.value:
            conflicts.append(
                TimeframeConflict(
                    kind=ConflictKind.BIAS_SETUP,
                    detail=(
                        f"M15 setup direction {setup.direction.value} conflicts "
                        f"with H4 bias {bias.bias.value}"
                    ),
                    timeframes=(config.bias_timeframe, config.setup_timeframe),
                )
            )
    if setup is not None and confirmation is not None:
        if not confirmation.setup_still_valid:
            conflicts.append(
                TimeframeConflict(
                    kind=ConflictKind.SETUP_CONFIRMATION,
                    detail="M5 evaluation invalidated the M15 setup",
                    timeframes=(config.setup_timeframe, config.entry_timeframe),
                )
            )
        else:
            m5_closed = closed_candles(m5_candles, as_of)
            if m5_closed:
                m5_structure = analyze_structure(m5_candles, config, as_of)
                if (
                    m5_structure.trend is not Trend.RANGING
                    and m5_structure.trend.value != setup.direction.value
                ):
                    conflicts.append(
                        TimeframeConflict(
                            kind=ConflictKind.SETUP_CONFIRMATION,
                            detail=(
                                f"M5 structure trend {m5_structure.trend.value} "
                                f"conflicts with setup {setup.direction.value}"
                            ),
                            timeframes=(config.setup_timeframe, config.entry_timeframe),
                        )
                    )
    return conflicts


def analyze(
    symbol: str,
    h4_candles: Sequence[Candle],
    m15_candles: Sequence[Candle],
    m5_candles: Sequence[Candle],
    config: Optional[SMCConfig] = None,
    *,
    as_of: datetime,
    spread_ok: Optional[bool] = None,
    strategy_version: str = "smc-phase3-v1",
) -> AnalysisBundle:
    """Run the full deterministic pipeline at a single point in time."""
    config = config or SMCConfig()
    _assert_timeframe(h4_candles, config.bias_timeframe)
    _assert_timeframe(m15_candles, config.setup_timeframe)
    _assert_timeframe(m5_candles, config.entry_timeframe)
    for candle in (*h4_candles, *m15_candles, *m5_candles):
        if candle.symbol != symbol:
            raise ValueError(f"candle symbol {candle.symbol!r} != {symbol!r}")

    bias = compute_bias(h4_candles, config, as_of)
    m15_structure = analyze_structure(m15_candles, config, as_of)
    order_blocks = build_order_blocks(
        m15_candles, m15_structure, config, as_of
    )
    fair_value_gaps = detect_fvgs(m15_candles, config, as_of)

    m15_closed = closed_candles(m15_candles, as_of)
    m15_liquidity = liquidity_context_from(
        m15_structure.swings,
        m15_closed[-1].close if m15_closed else bias.premium_discount.price,
    )

    setup = identify_setup(
        bias,
        m15_candles,
        m15_structure,
        order_blocks,
        fair_value_gaps,
        config,
        as_of,
    )

    confirmation = None
    if setup is not None:
        ob = next(
            (block for block in order_blocks if block.ob_id == setup.ob_id), None
        )
        if ob is not None:
            confirmation = confirm_setup(
                setup,
                ob,
                m5_candles,
                m15_candles,
                config,
                as_of,
                spread_ok=spread_ok,
            )

    conflicts = _detect_conflicts(
        bias,
        setup,
        confirmation,
        m15_structure,
        m5_candles,
        config,
        as_of,
    )

    return AnalysisBundle(
        symbol=symbol,
        strategy_version=strategy_version,
        engine_version=ENGINE_VERSION,
        config_hash=config.config_hash,
        as_of=as_of,
        bias=bias,
        structure=m15_structure,
        setup=setup,
        confirmation=confirmation,
        order_blocks=tuple(order_blocks),
        fair_value_gaps=fair_value_gaps,
        liquidity=m15_liquidity,
        conflicts=tuple(conflicts),
    )
