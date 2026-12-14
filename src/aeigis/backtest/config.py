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

#: Every named strategy preset the backtester, evidence recorder and live
#: analyst accept. ``BacktestConfig.for_preset`` is the single mapping.
PRESET_NAMES: tuple[str, ...] = (
    "tcr",
    "tcr_tuned",
    "baseline",
    "tradeable",
    "tradeable_quality",
    "tradeable_tcr_hours",
    "legacy",
)


class TieBreak(str, Enum):
    """Resolution when a single bar touches both stop loss and take profit."""

    SL_FIRST = "SL_FIRST"
    TP_FIRST = "TP_FIRST"


class StopMode(str, Enum):
    """Where the protective stop is placed relative to the setup.

    ``OB_EDGE`` places the stop just beyond the order-block edge, which is the
    original behaviour but is easily wicked through. ``STRUCTURE`` places it
    beyond the swing that anchors the setup, plus an ATR buffer, so normal
    retest wicks do not stop the trade out.
    """

    OB_EDGE = "ob_edge"
    STRUCTURE = "structure"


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
    stop_mode: StopMode = StopMode.OB_EDGE
    structure_stop_atr_multiple: Decimal = Decimal("0.5")
    structure_stop_atr_bars: int = Field(default=14, ge=1)
    breakeven_at_r: Optional[Decimal] = None
    tie_break: TieBreak = TieBreak.SL_FIRST
    partial_fill_fraction: Optional[Decimal] = None
    max_spread: Optional[Decimal] = None

    @field_validator(
        "slippage_per_side",
        "reward_multiple",
        "sl_buffer",
        "structure_stop_atr_multiple",
        "breakeven_at_r",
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
        if self.structure_stop_atr_multiple < 0:
            raise ValueError("structure_stop_atr_multiple must be >= 0")
        if self.breakeven_at_r is not None and self.breakeven_at_r <= 0:
            raise ValueError("breakeven_at_r must be > 0 when set")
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
        """Higher-frequency core-SMC preset with the simple risk profile.

        The default exit anchors the stop beyond setup structure (plus an ATR
        buffer) and uses a 2R target with a breakeven stop at +1R. A 3R target
        with a stop at the order-block edge is still reachable by overriding
        ``execution``.
        """
        values: dict[str, object] = {
            "initial_balance": initial_balance,
            "smc": SMCPresets.tradeable(),
            "risk": RiskConfig.simple(),
            "execution": ExecutionConfig(
                reward_multiple=Decimal("2.0"),
                stop_mode=StopMode.STRUCTURE,
                breakeven_at_r=Decimal("1.0"),
            ),
        }
        values.update(overrides)
        return cls(**values)

    @classmethod
    def tradeable_quality(
        cls,
        *,
        initial_balance: Decimal = Decimal("10000"),
        **overrides: object,
    ) -> "BacktestConfig":
        """Tradeable preset plus the optional entry-quality filters.

        Uses the same structure stop, breakeven-at-1R and 2R target as
        :meth:`tradeable`; only the SMC entry-quality gates differ (SPD and an
        FVG inside the order block by default). This keeps the A/B comparison
        honest: exits and risk are identical, only entries are filtered.
        """
        values: dict[str, object] = {
            "initial_balance": initial_balance,
            "smc": SMCPresets.tradeable_quality(),
            "risk": RiskConfig.simple(),
            "execution": ExecutionConfig(
                reward_multiple=Decimal("2.0"),
                stop_mode=StopMode.STRUCTURE,
                breakeven_at_r=Decimal("1.0"),
            ),
        }
        values.update(overrides)
        return cls(**values)

    @classmethod
    def for_preset(
        cls,
        preset: str,
        *,
        initial_balance: Decimal = Decimal("10000"),
    ) -> "BacktestConfig":
        """Return the full config for a named strategy preset.

        Single source of truth for the backtester, the evidence recorder and the
        live analyst, so a phone trade plan can never drift from the config that
        was measured.
        """
        name = str(preset).strip().lower()
        if name == "tcr":
            return cls.tcr(initial_balance=initial_balance)
        if name == "tradeable":
            return cls.tradeable(initial_balance=initial_balance)
        if name == "tradeable_quality":
            return cls.tradeable_quality(initial_balance=initial_balance)
        if name == "tradeable_tcr_hours":
            return cls.tradeable(
                initial_balance=initial_balance,
                smc=SMCPresets.tradeable_tcr_hours(),
            )
        if name in {"tcr_tuned", "baseline"}:
            smc = (
                SMCPresets.tcr_tuned()
                if name == "tcr_tuned"
                else SMCPresets.baseline()
            )
            return cls.tcr(
                initial_balance=initial_balance,
                smc=smc,
                risk=RiskConfig(
                    risk_per_trade_pct=Decimal("1.5"),
                    max_total_exposure_pct=Decimal("5000"),
                    max_daily_loss_pct=Decimal("5"),
                ),
            )
        if name == "legacy":
            return cls(initial_balance=initial_balance)
        raise ValueError(
            f"unknown strategy preset {preset!r}; expected one of {list(PRESET_NAMES)}"
        )

    @property
    def smc_config_hash(self) -> str:
        return self.smc.config_hash

    @property
    def risk_config_hash(self) -> str:
        return self.risk.config_hash

    @property
    def config_hash(self) -> str:
        return stable_hash(self.model_dump(mode="json"))
