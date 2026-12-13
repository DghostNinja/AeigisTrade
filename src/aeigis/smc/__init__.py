"""Deterministic SMC engine (Phase 3).

Pure functions over normalized closed candles: swings, BOS/CHoCH, trend/range,
H4 bias, M15 setup, order-block lifecycle, M5 confirmation, MTF coordination,
canonical serialization and optional chart annotations.
"""
from aeigis.smc.annotations import (
    ChartAnnotations,
    OptionalDependencyError,
    PriceMarker,
    PriceZone,
    build_annotations,
    render_png,
)
from aeigis.smc.bias import classify_bias, compute_bias
from aeigis.smc.config import SMCPresets, SMCConfig
from aeigis.smc.confirmation import confirm_setup
from aeigis.smc.enums import (
    Bias,
    ConflictKind,
    Direction,
    MitigationRule,
    OBDefinition,
    OBStatus,
    PremiumDiscount,
    StructureKind,
    SwingKind,
    Trend,
)
from aeigis.smc.liquidity import (
    detect_fvgs,
    liquidity_context_from,
    premium_discount_from_closed,
)
from aeigis.smc.models import (
    AnalysisBundle,
    BiasResult,
    Confirmation,
    FairValueGap,
    LiquidityContext,
    LiquidityLevel,
    OrderBlock,
    PremiumDiscountZone,
    SetupCandidate,
    StructureEvent,
    StructureResult,
    SwingPoint,
    TimeframeConflict,
)
from aeigis.smc.mtf import ENGINE_VERSION, analyze
from aeigis.smc.order_blocks import (
    build_order_blocks,
    update_ob_lifecycle,
)
from aeigis.smc.serialization import canonical_json, stable_hash
from aeigis.smc.setup import identify_setup
from aeigis.smc.tcr import (
    InducementInfo,
    SpdInfo,
    SweepInfo,
    continuation_ok,
    entry_spd,
    find_inducement,
    find_liquidity_sweep,
    next_zone_clearance,
    ob_contains_fvg,
    premium_discount_ok,
    target_levels,
    within_trade_window,
)
from aeigis.smc.structure import analyze_structure
from aeigis.smc.swings import detect_swings
from aeigis.smc.utils import closed_candles

__all__ = [
    "AnalysisBundle",
    "Bias",
    "BiasResult",
    "ChartAnnotations",
    "Confirmation",
    "ConflictKind",
    "Direction",
    "ENGINE_VERSION",
    "FairValueGap",
    "LiquidityContext",
    "LiquidityLevel",
    "MitigationRule",
    "OBDefinition",
    "OBStatus",
    "OptionalDependencyError",
    "OrderBlock",
    "PremiumDiscount",
    "PremiumDiscountZone",
    "PriceMarker",
    "PriceZone",
    "SMCConfig",
    "SMCPresets",
    "SetupCandidate",
    "StructureEvent",
    "StructureKind",
    "StructureResult",
    "SwingKind",
    "SwingPoint",
    "TimeframeConflict",
    "Trend",
    "analyze",
    "analyze_structure",
    "build_annotations",
    "build_order_blocks",
    "canonical_json",
    "classify_bias",
    "closed_candles",
    "compute_bias",
    "confirm_setup",
    "detect_fvgs",
    "detect_swings",
    "identify_setup",
    "InducementInfo",
    "SweepInfo",
    "SpdInfo",
    "continuation_ok",
    "entry_spd",
    "find_inducement",
    "find_liquidity_sweep",
    "next_zone_clearance",
    "ob_contains_fvg",
    "premium_discount_ok",
    "target_levels",
    "within_trade_window",
    "liquidity_context_from",
    "premium_discount_from_closed",
    "render_png",
    "stable_hash",
    "update_ob_lifecycle",
]
