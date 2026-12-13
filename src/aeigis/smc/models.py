"""Immutable analysis output models for the SMC engine (ARCHITECTURE §4.2)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Optional

from aeigis.contracts.enums import Timeframe
from aeigis.smc.enums import (
    Bias,
    ConflictKind,
    Direction,
    OBStatus,
    PremiumDiscount,
    StructureKind,
    SwingKind,
    Trend,
)


@dataclass(frozen=True)
class SwingPoint:
    symbol: str
    timeframe: Timeframe
    index: int
    price: Decimal
    time: datetime
    kind: SwingKind
    strength: float
    confirm_index: int
    confirmed_time: datetime


@dataclass(frozen=True)
class StructureEvent:
    event_id: str
    symbol: str
    timeframe: Timeframe
    kind: StructureKind
    direction: Direction
    break_index: int
    break_time: datetime
    break_close: Decimal
    reference_price: Decimal
    reference_swing: SwingPoint
    confirmed_time: datetime


@dataclass(frozen=True)
class StructureResult:
    symbol: str
    timeframe: Timeframe
    as_of: datetime
    swings: tuple[SwingPoint, ...]
    events: tuple[StructureEvent, ...]
    trend: Trend
    range_high: Optional[Decimal]
    range_low: Optional[Decimal]

    @property
    def last_event(self) -> Optional[StructureEvent]:
        return self.events[-1] if self.events else None


@dataclass(frozen=True)
class FairValueGap:
    fvg_id: str
    symbol: str
    timeframe: Timeframe
    direction: Direction
    upper: Decimal
    lower: Decimal
    formed_index: int
    formed_time: datetime
    filled: bool
    filled_time: Optional[datetime]


@dataclass(frozen=True)
class LiquidityLevel:
    side: str
    price: Decimal
    time: datetime
    source_index: int


@dataclass(frozen=True)
class LiquidityContext:
    price: Decimal
    buy_side_levels: tuple[LiquidityLevel, ...]
    sell_side_levels: tuple[LiquidityLevel, ...]
    nearest_above: Optional[LiquidityLevel]
    nearest_below: Optional[LiquidityLevel]


@dataclass(frozen=True)
class PremiumDiscountZone:
    price: Decimal
    range_high: Decimal
    range_low: Decimal
    equilibrium: Decimal
    zone: PremiumDiscount


@dataclass(frozen=True)
class BiasResult:
    symbol: str
    timeframe: Timeframe
    bias: Bias
    trend: Trend
    reasons: tuple[str, ...]
    premium_discount: PremiumDiscountZone
    liquidity: LiquidityContext
    structure: StructureResult
    computed_at: datetime


@dataclass(frozen=True)
class OrderBlock:
    ob_id: str
    symbol: str
    timeframe: Timeframe
    direction: Direction
    high: Decimal
    low: Decimal
    origin_event_id: str
    origin_event_kind: StructureKind
    origin_break_index: int
    formed_index: int
    formed_time: datetime
    confirmed_time: datetime
    status: OBStatus
    mitigation_times: tuple[datetime, ...]
    penetration: float
    fully_mitigated_time: Optional[datetime]
    invalidated_time: Optional[datetime]
    age_bars: int
    is_stale: bool
    displacement_body: Decimal
    displacement_avg_range: Decimal
    displacement_ratio: float
    tested_count: int = 0


@dataclass(frozen=True)
class SetupCandidate:
    setup_id: str
    symbol: str
    timeframe: Timeframe
    direction: Direction
    bias: Bias
    bos_event_id: str
    bos_break_time: datetime
    bos_break_close: Decimal
    bos_reference_price: Decimal
    ob_id: str
    ob_low: Decimal
    ob_high: Decimal
    ob_status: OBStatus
    ob_formed_time: datetime
    displacement_time: datetime
    fvg_refs: tuple[str, ...]
    liquidity_notes: tuple[str, ...]
    reasons: tuple[str, ...]
    created_at: datetime
    valid_until: datetime
    valid: bool
    liquidity_sweep: bool = False
    swept_level: Optional[Decimal] = None
    sweep_time: Optional[datetime] = None
    idm_level: Optional[Decimal] = None
    inducement_found: bool = False
    ob_has_fvg: bool = False
    premium_discount_ok: bool = False
    trade_window_ok: bool = False
    continuation_ok: bool = False
    next_zone_clear: bool = False
    next_zone_level: Optional[Decimal] = None
    target_price: Optional[Decimal] = None
    target_r_multiple: float = 3.0
    no_trade_reason: Optional[str] = None


@dataclass(frozen=True)
class Confirmation:
    setup_id: str
    reached_zone: bool
    zone_touch_time: Optional[datetime]
    rejection_ok: bool
    rejection_time: Optional[datetime]
    micro_bos_ref: Optional[str]
    micro_bos_required: bool
    spread_ok: bool
    volatility_ok: bool
    setup_still_valid: bool
    entry_confirmed: bool
    evaluated_at: datetime
    reasons: tuple[str, ...]
    trade_window_ok: bool = True
    spd_ok: bool = True
    spd_zone: Optional[str] = None
    spd_equilibrium: Optional[Decimal] = None


@dataclass(frozen=True)
class TimeframeConflict:
    kind: ConflictKind
    detail: str
    timeframes: tuple[Timeframe, ...]


@dataclass(frozen=True)
class AnalysisBundle:
    symbol: str
    strategy_version: str
    engine_version: str
    config_hash: str
    as_of: datetime
    bias: BiasResult
    structure: StructureResult
    setup: Optional[SetupCandidate]
    confirmation: Optional[Confirmation]
    order_blocks: tuple[OrderBlock, ...]
    fair_value_gaps: tuple[FairValueGap, ...]
    liquidity: LiquidityContext
    conflicts: tuple[TimeframeConflict, ...]
