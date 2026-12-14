"""Frozen, hashed SMC strategy configuration.

Every engine entry point takes an ``SMCConfig``. The config is immutable and
its SHA-256 ``config_hash`` is embedded in every ``AnalysisBundle`` so an
analysis can be traced back to the exact strategy definitions that produced it
(spec §3, §14.10). Changing any field changes the hash.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aeigis.contracts.enums import Timeframe
from aeigis.smc.enums import MitigationRule, OBDefinition
from aeigis.smc.serialization import stable_hash

TCR_TRADE_WINDOWS: tuple[str, ...] = ("08:00-10:00", "13:00-15:00")
TCR_TIMEZONE_OFFSET_MINUTES = 60


def _parse_window(value: str) -> tuple[int, int]:
    text = str(value).strip()
    parts = text.split("-")
    if len(parts) != 2:
        raise ValueError(f"trade window must be HH:MM-HH:MM, got {value!r}")
    minutes: list[int] = []
    for part in parts:
        clock = part.strip()
        if clock == "24:00":
            minutes.append(24 * 60)
            continue
        bits = clock.split(":")
        if len(bits) != 2:
            raise ValueError(f"trade window must be HH:MM-HH:MM, got {value!r}")
        try:
            hour, minute = int(bits[0]), int(bits[1])
        except ValueError as exc:
            raise ValueError(
                f"trade window must be HH:MM-HH:MM, got {value!r}"
            ) from exc
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"trade window time out of range: {value!r}")
        minutes.append(hour * 60 + minute)
    if minutes[0] == minutes[1]:
        raise ValueError("trade window start and end must differ")
    return minutes[0], minutes[1]


class SMCConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    swing_lookback: int = Field(default=2, ge=1)
    displacement_threshold: float = Field(default=1.5, gt=0.0)
    displacement_lookback: int = Field(default=10, ge=1)
    # Optional entry-quality boost: reject a setup unless the order block's
    # displacement ratio clears ``displacement_threshold + this`` (0 keeps the
    # base threshold). Used by SMCPresets.tradeable_quality().
    min_displacement_boost: float = Field(default=0.0, ge=0.0)
    ob_search_lookback: int = Field(default=20, ge=1)
    ob_max_age_bars: int = Field(default=100, ge=1)
    ob_definition: OBDefinition = OBDefinition.WICK
    mitigation_rule: MitigationRule = MitigationRule.WICK
    ob_from_choch: bool = True
    premium_discount_lookback: int = Field(default=50, ge=2)
    liquidity_lookback: int = Field(default=100, ge=2)
    fvg_lookback: int = Field(default=50, ge=3)
    setup_ttl_bars: int = Field(default=40, ge=1)
    rejection_close_beyond_midpoint: bool = True
    require_micro_bos: bool = False
    micro_bos_lookback: int = Field(default=1, ge=1)
    volatility_lookback: int = Field(default=20, ge=2)
    max_volatility_multiple: float = Field(default=3.0, gt=0.0)
    bias_timeframe: Timeframe = Timeframe.H4
    setup_timeframe: Timeframe = Timeframe.M15
    entry_timeframe: Timeframe = Timeframe.M5

    # TCR (Trend Continuation and Reversal) gates. These are the
    # authoritative defaults from docs/TRADER_PLAYBOOK_TCR.md.
    require_liquidity_sweep: bool = True
    liquidity_sweep_lookback: int = Field(default=20, ge=1)
    require_inducement: bool = True
    # Optional entry-quality alias for the IDM gate. Set when a profile wants
    # inducement required without using the legacy ``require_inducement`` flag.
    require_idm: bool = False
    inducement_lookback: int = Field(default=20, ge=1)
    require_fvg_in_ob: bool = True
    require_premium_discount_entry: bool = True
    # Optional entry-quality gate: at the M5 entry require price in discount
    # for buys / premium for sells relative to the recent M5 dealing range.
    require_spd: bool = False
    spd_lookback: int = Field(default=50, ge=2)
    fvg_or_premium: bool = False
    require_trade_window: bool = True
    trade_windows: tuple[str, ...] = TCR_TRADE_WINDOWS
    trade_timezone_offset_minutes: int = Field(
        default=TCR_TIMEZONE_OFFSET_MINUTES, ge=-720, le=840
    )
    target_r_multiple: float = Field(default=3.0, gt=0.0)
    min_target_clearance: float = Field(default=0.5, ge=0.0)
    ob_max_tests: int = Field(default=2, ge=0)
    continuation_preference: bool = True

    @field_validator("trade_windows")
    @classmethod
    def _validate_windows(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        windows = tuple(str(item).strip() for item in value)
        if not windows or any(not item for item in windows):
            raise ValueError("trade_windows must contain at least one window")
        for window in windows:
            _parse_window(window)
        return windows

    @model_validator(mode="after")
    def _distinct_timeframes(self) -> "SMCConfig":
        seen = {self.bias_timeframe, self.setup_timeframe, self.entry_timeframe}
        if len(seen) != 3:
            raise ValueError("bias/setup/entry timeframes must be distinct")
        return self

    @property
    def timeframes(self) -> tuple[Timeframe, Timeframe, Timeframe]:
        return (self.bias_timeframe, self.setup_timeframe, self.entry_timeframe)

    @property
    def config_hash(self) -> str:
        return stable_hash(self.model_dump(mode="json"))


class SMCPresets:
    """Named strategy profiles.

    ``tcr`` applies every rule from ``docs/TRADER_PLAYBOOK_TCR.md``: liquidity
    sweep, inducement/IDM, FVG inside the order block, H4 premium/discount
    alignment, the 08:00-10:00 and 13:00-15:00 WAT entry windows, a 1:3 target,
    next-zone clearance, a two-test order-block limit and continuation
    preference. ``legacy`` restores the pre-TCR engine behaviour and exists so
    older fixtures and non-TCR research remain reproducible.
    """

    @staticmethod
    def tcr(**overrides: object) -> SMCConfig:
        values: dict[str, object] = {
            "require_liquidity_sweep": True,
            "liquidity_sweep_lookback": 20,
            "require_inducement": True,
            "inducement_lookback": 20,
            "require_fvg_in_ob": True,
            "require_premium_discount_entry": True,
            "require_trade_window": True,
            "trade_windows": TCR_TRADE_WINDOWS,
            "trade_timezone_offset_minutes": TCR_TIMEZONE_OFFSET_MINUTES,
            "target_r_multiple": 3.0,
            "min_target_clearance": 0.5,
            "ob_max_tests": 2,
            "continuation_preference": True,
        }
        values.update(overrides)
        return SMCConfig(**values)

    @staticmethod
    def tcr_tuned(**overrides: object) -> SMCConfig:
        """Pragmatic TCR profile meant to actually trade.

        Keeps the headline rules (FVG inside the order block, premium/discount
        entry) plus core structure, and relaxes the gates that starved the
        strict preset: liquidity sweep and inducement become optional, and the
        entry windows widen to the London and New York sessions. Used to
        measure a realistic, still selective edge instead of zero trades.
        """
        values: dict[str, object] = {
            "require_liquidity_sweep": False,
            "require_inducement": False,
            "require_fvg_in_ob": True,
            "require_premium_discount_entry": True,
            "fvg_or_premium": True,
            "require_trade_window": True,
            "trade_windows": ("08:00-12:00", "13:00-17:00"),
            "trade_timezone_offset_minutes": TCR_TIMEZONE_OFFSET_MINUTES,
            "target_r_multiple": 3.0,
            "min_target_clearance": 0.25,
            "ob_max_tests": 3,
            "continuation_preference": True,
            "rejection_close_beyond_midpoint": False,
            "setup_ttl_bars": 60,
        }
        values.update(overrides)
        return SMCConfig(**values)

    @staticmethod
    def baseline(**overrides: object) -> SMCConfig:
        """Clean baseline: core SMC only (H4 bias, BOS, order-block retest) with
        a 1:3 target and London/New York session filter. No stacked quality
        gates (no sweep, inducement, FVG or premium/discount requirements).
        Meant to produce a tradeable sample so the edge can be measured."""
        values: dict[str, object] = {
            "require_liquidity_sweep": False,
            "require_inducement": False,
            "require_fvg_in_ob": False,
            "require_premium_discount_entry": False,
            "fvg_or_premium": False,
            "require_trade_window": True,
            "trade_windows": ("08:00-12:00", "13:00-17:00"),
            "trade_timezone_offset_minutes": TCR_TIMEZONE_OFFSET_MINUTES,
            "target_r_multiple": 3.0,
            "min_target_clearance": 0.0,
            "ob_max_tests": 5,
            "continuation_preference": False,
            "rejection_close_beyond_midpoint": False,
            "setup_ttl_bars": 60,
        }
        values.update(overrides)
        return SMCConfig(**values)

    @staticmethod
    def tradeable(**overrides: object) -> SMCConfig:
        """Higher-frequency core-SMC profile meant to actually fill trades.

        It keeps only the structural core: H4 bias, an aligned M15 BOS and a
        fresh unmitigated order block. Every stacked quality gate (liquidity
        sweep, inducement, FVG inside the block, premium/discount location and
        continuation preference) is off. The entry still needs price to return
        to the order block inside a wide London/New York window, but a plain
        directional reaction or displacement is enough (no perfect rejection
        candle beyond the midpoint). Target stays 1:3 and the session filter
        stays on. This exists to measure a tradeable sample, not to promise an
        edge.
        """
        values: dict[str, object] = {
            "swing_lookback": 1,
            "displacement_threshold": 1.1,
            "displacement_lookback": 10,
            "ob_search_lookback": 20,
            "ob_max_age_bars": 200,
            "require_liquidity_sweep": False,
            "require_inducement": False,
            "require_fvg_in_ob": False,
            "require_premium_discount_entry": False,
            "fvg_or_premium": False,
            "require_trade_window": True,
            "trade_windows": ("08:00-13:00", "13:00-22:00"),
            "trade_timezone_offset_minutes": TCR_TIMEZONE_OFFSET_MINUTES,
            "target_r_multiple": 3.0,
            "min_target_clearance": 0.0,
            "ob_max_tests": 10,
            "continuation_preference": False,
            "rejection_close_beyond_midpoint": False,
            "setup_ttl_bars": 120,
        }
        values.update(overrides)
        return SMCConfig(**values)

    @staticmethod
    def tradeable_quality(**overrides: object) -> SMCConfig:
        """Tradeable core plus optional entry-quality filters.

        Builds on :meth:`tradeable` (same core SMC and session window) and adds
        three independently switchable entry-quality gates:

        * ``require_spd`` rejects an M5 entry that is not in discount for buys
          or premium for sells relative to the recent M5 dealing range (Sell
          Premium, Buy Discount).
        * ``require_fvg_in_ob`` rejects an order block that does not contain an
          unfilled fair value gap / imbalance.
        * ``require_idm`` rejects a setup with no inducement (IDM/mitigation
          block) preceding the entry.
        * ``min_displacement_boost`` optionally raises the displacement ratio a
          setup's order block must clear.

        The A/B comparison uses ``require_spd`` plus ``require_fvg_in_ob`` by
        default. Every filter can be overridden per call.
        """
        values: dict[str, object] = {
            "swing_lookback": 1,
            "displacement_threshold": 1.1,
            "displacement_lookback": 10,
            "ob_search_lookback": 20,
            "ob_max_age_bars": 200,
            "require_liquidity_sweep": False,
            "require_inducement": False,
            "require_idm": False,
            "require_fvg_in_ob": True,
            "require_premium_discount_entry": False,
            "require_spd": True,
            "spd_lookback": 50,
            "fvg_or_premium": False,
            "require_trade_window": True,
            "trade_windows": ("08:00-13:00", "13:00-22:00"),
            "trade_timezone_offset_minutes": TCR_TIMEZONE_OFFSET_MINUTES,
            "target_r_multiple": 3.0,
            "min_target_clearance": 0.0,
            "ob_max_tests": 10,
            "continuation_preference": False,
            "rejection_close_beyond_midpoint": False,
            "setup_ttl_bars": 120,
            "min_displacement_boost": 0.0,
        }
        values.update(overrides)
        return SMCConfig(**values)

    @staticmethod
    def tradeable_tcr_hours(**overrides: object) -> SMCConfig:
        """Tradeable core restricted to the trader's own entry windows.

        ``tradeable`` widened the session filter to 08:00-13:00 and 13:00-22:00
        local to manufacture a measurable sample. Those extra hours (chiefly
        15:00-22:00 local) are not part of the TCR model and were the losing
        bucket in every 180 day run, so this preset keeps the same entries but
        restores the playbook windows: 08:00-10:00 and 13:00-15:00 WAT.
        """
        return SMCPresets.tradeable(
            trade_windows=TCR_TRADE_WINDOWS,
            trade_timezone_offset_minutes=TCR_TIMEZONE_OFFSET_MINUTES,
            **overrides,
        )

    @staticmethod
    def legacy(**overrides: object) -> SMCConfig:
        values: dict[str, object] = {
            "require_liquidity_sweep": False,
            "require_inducement": False,
            "require_fvg_in_ob": False,
            "require_premium_discount_entry": False,
            "require_trade_window": False,
            "trade_windows": ("00:00-24:00",),
            "trade_timezone_offset_minutes": 0,
            "target_r_multiple": 3.0,
            "min_target_clearance": 0.0,
            "ob_max_tests": 2,
            "continuation_preference": False,
        }
        values.update(overrides)
        return SMCConfig(**values)
