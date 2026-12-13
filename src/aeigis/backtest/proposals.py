"""Translate SMC analysis bundles into deterministic trade proposals.

This module contains *only* the mapping from an already-confirmed SMC setup to
entry/stop/target levels. It deliberately imports the Phase 3 engine types and
does not re-implement any bias, BOS, order-block or confirmation logic.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.backtest.config import BacktestConfig, ExecutionConfig, StopMode
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle
from aeigis.smc.enums import Direction, SwingKind
from aeigis.smc.models import AnalysisBundle, SetupCandidate, SwingPoint
from aeigis.smc.tcr import next_zone_clearance

from aeigis.backtest.regime import tag_regime


def _average_true_range(closed_m5: Sequence[Candle], bars: int) -> Decimal:
    """Simple average true range over the most recent ``bars`` M5 closes."""
    if bars < 1:
        return Decimal("0")
    window = list(closed_m5)[-(bars + 1) :]
    if len(window) < 2:
        return Decimal("0")
    ranges: list[Decimal] = []
    previous_close = window[0].close
    for candle in window[1:]:
        ranges.append(
            max(
                candle.high - candle.low,
                abs(candle.high - previous_close),
                abs(candle.low - previous_close),
            )
        )
        previous_close = candle.close
    if not ranges:
        return Decimal("0")
    return sum(ranges, Decimal("0")) / Decimal(len(ranges))


def _anchor_swing(
    setup: SetupCandidate,
    swings: Sequence[SwingPoint],
    kind: SwingKind,
) -> Optional[SwingPoint]:
    """Most recent confirmed swing of ``kind`` at or before the order block."""
    prior = [
        swing
        for swing in swings
        if swing.kind is kind and swing.time <= setup.ob_formed_time
    ]
    if not prior:
        return None
    return max(prior, key=lambda swing: swing.index)


def resolve_stop_price(
    setup: SetupCandidate,
    swings: Sequence[SwingPoint],
    execution: ExecutionConfig,
    closed_m5: Sequence[Candle],
) -> Decimal:
    """Return the stop price for a setup under the configured stop mode.

    ``ob_edge`` keeps the legacy stop just beyond the order-block edge.
    ``structure`` anchors beyond the most recent swing that precedes the order
    block, then adds the configured ATR multiple plus the explicit price buffer
    so a normal retest wick cannot take the stop out.
    """
    if execution.stop_mode is StopMode.OB_EDGE:
        if setup.direction is Direction.BULLISH:
            return setup.ob_low - execution.sl_buffer
        return setup.ob_high + execution.sl_buffer

    buffer = execution.sl_buffer
    if execution.structure_stop_atr_multiple > Decimal("0"):
        atr = _average_true_range(closed_m5, execution.structure_stop_atr_bars)
        buffer += execution.structure_stop_atr_multiple * atr

    if setup.direction is Direction.BULLISH:
        anchor = setup.ob_low
        swing = _anchor_swing(setup, swings, SwingKind.LOW)
        if swing is not None:
            anchor = min(anchor, swing.price)
        return anchor - buffer

    anchor = setup.ob_high
    swing = _anchor_swing(setup, swings, SwingKind.HIGH)
    if swing is not None:
        anchor = max(anchor, swing.price)
    return anchor + buffer


@dataclass(frozen=True)
class TradeProposal:
    proposal_id: str
    symbol: str
    venue: Venue
    side: Side
    setup_timeframe: Timeframe
    setup_id: str
    entry_price: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    created_at: datetime
    rationale: tuple[str, ...]
    regime: str


def build_proposal(
    bundle: AnalysisBundle,
    closed_m5: Sequence[Candle],
    config: BacktestConfig,
    *,
    venue: Venue,
) -> Optional[TradeProposal]:
    setup = bundle.setup
    confirmation = bundle.confirmation
    if setup is None or confirmation is None:
        return None
    if not setup.valid or not confirmation.entry_confirmed:
        return None
    if not closed_m5:
        return None

    entry = closed_m5[-1].close
    execution = config.execution
    direction = setup.direction
    stop_loss = resolve_stop_price(
        setup,
        bundle.structure.swings,
        execution,
        closed_m5,
    )
    if direction is Direction.BULLISH:
        side = Side.LONG
        if entry <= stop_loss or stop_loss <= Decimal("0"):
            return None
        risk_price = entry - stop_loss
        take_profit = entry + execution.reward_multiple * risk_price
    else:
        side = Side.SHORT
        if entry >= stop_loss:
            return None
        risk_price = stop_loss - entry
        take_profit = entry - execution.reward_multiple * risk_price

    if risk_price <= Decimal("0"):
        return None

    clear, _blocked = next_zone_clearance(
        direction,
        entry,
        stop_loss,
        take_profit,
        bundle.structure.swings,
        config.smc,
        mitigated_at=setup.bos_break_close,
    )
    if not clear:
        return None

    proposal_id = f"BT:{bundle.symbol}:{setup.setup_id}"
    rationale = (
        f"H4 bias {bundle.bias.bias.value}",
        f"M15 setup {setup.setup_id} order block {setup.ob_low}-{setup.ob_high}",
        f"M5 confirmation at {confirmation.evaluated_at.isoformat()}",
        f"entry {entry} stop {stop_loss} target {take_profit} "
        f"(reward multiple {execution.reward_multiple}, "
        f"stop mode {execution.stop_mode.value})",
    )
    return TradeProposal(
        proposal_id=proposal_id,
        symbol=bundle.symbol,
        venue=venue,
        side=side,
        setup_timeframe=setup.timeframe,
        setup_id=setup.setup_id,
        entry_price=entry,
        stop_loss=stop_loss,
        take_profit=take_profit,
        created_at=closed_m5[-1].close_time,
        rationale=rationale,
        regime=tag_regime(bundle.bias.trend).value,
    )
