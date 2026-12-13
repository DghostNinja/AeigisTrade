"""Frozen, hashed configuration for the Phase 5 backtester.

The backtester never redefines strategy or risk logic: it embeds the existing
``SMCConfig`` and ``RiskConfig`` and only adds execution/account settings.
Any change to a nested engine config changes ``config_hash`` and therefore the
reproducible report metadata.
"""
from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aeigis.risk.config import RiskConfig
from aeigis.risk.hashing import stable_hash
from aeigis.smc.config import SMCPresets, SMCConfig


class TieBreak(str, Enum):
    """Resolution when a single bar touches both stop loss and take profit."""

    SL_FIRST = "SL_FIRST"
    TP_FIRST = "TP_FIRST"


class ExecutionConfig(BaseModel):
    """Execution realism knobs (spread, slippage, commission, partial fills)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    slippage_per_side: Decimal = Decimal("0")
    spread_overrides: dict[str, Decimal] = Field(default_factory=dict)
    commission_overrides: dict[str, Decimal] = Field(default_factory=dict)
    swap_long_overrides: dict[str, Decimal] = Field(default_factory=dict)
    swap_short_overrides: dict[str, Decimal] = Field(default_factory=dict)
    funding_rate_annual_overrides: dict[str, Decimal] = Field(default_factory=dict)
    swap_enabled: bool = True
    swap_rollover_hour_utc: int = 21
    reward_multiple: Decimal = Decimal("3.0")
    sl_buffer: Decimal = Decimal("0")
    tie_break: TieBreak = TieBreak.SL_FIRST
    partial_fill_fraction: Optional[Decimal] = None
    max_spread: Optional[Decimal] = None

    @field_validator(
        "slippage_per_side",
        "reward_multiple",
        "sl_buffer",
        "partial_fill_fraction",
        "max_spread",
        mode="before",
    )
    @classmethod
    def _decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else Decimal(str(value))

    @field_validator(
        "spread_overrides",
        "commission_overrides",
        "swap_long_overrides",
        "swap_short_overrides",
        "funding_rate_annual_overrides",
        mode="before",
    )
    @classmethod
    def _decimal_mapping(cls, value: object) -> dict[str, Decimal]:
        return {str(key): Decimal(str(item)) for key, item in dict(value).items()}

    @model_validator(mode="after")
    def _validate(self) -> "ExecutionConfig":
        if self.slippage_per_side < 0:
            raise ValueError("slippage_per_side must be >= 0")
        if self.reward_multiple <= 0:
            raise ValueError("reward_multiple must be > 0")
        if self.sl_buffer < 0:
            raise ValueError("sl_buffer must be >= 0")
        if self.partial_fill_fraction is not None and not (
            Decimal("0") < self.partial_fill_fraction <= Decimal("1")
        ):
            raise ValueError("partial_fill_fraction must be in (0, 1]")
        if self.max_spread is not None and self.max_spread < 0:
            raise ValueError("max_spread must be >= 0")
        if not 0 <= self.swap_rollover_hour_utc <= 23:
            raise ValueError("swap_rollover_hour_utc must be in 0..23")
        if any(value < 0 for value in self.spread_overrides.values()):
            raise ValueError("spread overrides must be >= 0")
        if any(value < 0 for value in self.commission_overrides.values()):
            raise ValueError("commission overrides must be >= 0")
        return self


class BacktestConfig(BaseModel):
    """Top-level backtest configuration (frozen + SHA-256 hashed)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    initial_balance: Decimal = Decimal("10000")
    smc: SMCConfig = Field(default_factory=SMCConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    kill_switch: bool = False

    @field_validator("initial_balance", mode="before")
    @classmethod
    def _decimal(cls, value: object) -> Decimal:
        return Decimal(str(value))

    @model_validator(mode="after")
    def _positive_balance(self) -> "BacktestConfig":
        if self.initial_balance <= 0:
            raise ValueError("initial_balance must be > 0")
        return self

    @classmethod
    def tcr(
        cls,
        *,
        initial_balance: Decimal = Decimal("10000"),
        **overrides: object,
    ) -> "BacktestConfig":
        """Backtest config using the authoritative TCR preset and 1.5% risk."""
        values: dict[str, object] = {
            "initial_balance": initial_balance,
            "smc": SMCPresets.tcr(),
            "risk": RiskConfig(risk_per_trade_pct=Decimal("1.5")),
            "execution": ExecutionConfig(reward_multiple=Decimal("3.0")),
        }
        values.update(overrides)
        return cls(**values)

    @classmethod
    def tradeable(
        cls,
        *,
        initial_balance: Decimal = Decimal("10000"),
        **overrides: object,
    ) -> "BacktestConfig":
        """Higher-frequency core-SMC preset with the simple risk profile."""
        values: dict[str, object] = {
            "initial_balance": initial_balance,
            "smc": SMCPresets.tradeable(),
            "risk": RiskConfig.simple(),
            "execution": ExecutionConfig(reward_multiple=Decimal("3.0")),
        }
        values.update(overrides)
        return cls(**values)

    @property
    def smc_config_hash(self) -> str:
        return self.smc.config_hash

    @property
    def risk_config_hash(self) -> str:
        return self.risk.config_hash

    @property
    def config_hash(self) -> str:
        return stable_hash(self.model_dump(mode="json"))
