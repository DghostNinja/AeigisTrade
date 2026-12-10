"""Frozen, hashed SMC strategy configuration.

Every engine entry point takes an ``SMCConfig``. The config is immutable and
its SHA-256 ``config_hash`` is embedded in every ``AnalysisBundle`` so an
analysis can be traced back to the exact strategy definitions that produced it
(spec §3, §14.10). Changing any field changes the hash.
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from aeigis.contracts.enums import Timeframe
from aeigis.smc.enums import MitigationRule, OBDefinition
from aeigis.smc.serialization import stable_hash


class SMCConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    swing_lookback: int = Field(default=2, ge=1)
    displacement_threshold: float = Field(default=1.5, gt=0.0)
    displacement_lookback: int = Field(default=10, ge=1)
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
