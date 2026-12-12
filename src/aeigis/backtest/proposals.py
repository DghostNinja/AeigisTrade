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

from aeigis.backtest.config import BacktestConfig
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle
from aeigis.smc.enums import Direction
from aeigis.smc.models import AnalysisBundle
from aeigis.smc.tcr import next_zone_clearance

from aeigis.backtest.regime import tag_regime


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
    if direction is Direction.BULLISH:
        side = Side.LONG
        stop_loss = setup.ob_low - execution.sl_buffer
        if entry <= stop_loss or stop_loss <= Decimal("0"):
            return None
        risk_price = entry - stop_loss
        take_profit = entry + execution.reward_multiple * risk_price
    else:
        side = Side.SHORT
        stop_loss = setup.ob_high + execution.sl_buffer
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
        f"(reward multiple {execution.reward_multiple})",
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
