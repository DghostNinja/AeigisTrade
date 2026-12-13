"""Frozen, validated, config-hashed risk limits (Phase 4).

The defaults implement the PROJECT_SPEC §5 demo limits. Every value is
configurable and validated; an unsafe or internally inconsistent configuration
is rejected at construction time rather than silently used.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aeigis.contracts.timestamps import ensure_utc
from aeigis.risk.hashing import stable_hash


def _parse_clock(value: str, *, allow_end_of_day: bool) -> int:
    text = str(value).strip()
    if text == "24:00":
        if not allow_end_of_day:
            raise ValueError("session start cannot be 24:00")
        return 24 * 60
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError(f"session time must be HH:MM, got {value!r}")
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError as exc:
        raise ValueError(f"session time must be HH:MM, got {value!r}") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"session time out of range: {value!r}")
    return hour * 60 + minute


class SessionWindow(BaseModel):
    """A UTC trading window. ``start`` inclusive, ``end`` exclusive.

    An overnight window (``start`` later than ``end``) wraps midnight. An empty
    session list on ``RiskConfig`` means no session restriction (24/7).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    start: str = "00:00"
    end: str = "24:00"
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)

    @field_validator("start")
    @classmethod
    def _validate_start(cls, value: str) -> str:
        _parse_clock(value, allow_end_of_day=False)
        return value

    @field_validator("end")
    @classmethod
    def _validate_end(cls, value: str) -> str:
        _parse_clock(value, allow_end_of_day=True)
        return value

    @field_validator("weekdays")
    @classmethod
    def _validate_weekdays(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        days = tuple(int(day) for day in value)
        if not days:
            raise ValueError("weekdays must not be empty")
        if any(day < 0 or day > 6 for day in days):
            raise ValueError("weekdays must be in 0..6 (Monday=0)")
        return tuple(sorted(set(days)))

    @model_validator(mode="after")
    def _non_zero_window(self) -> "SessionWindow":
        if _parse_clock(self.start, allow_end_of_day=False) == _parse_clock(
            self.end, allow_end_of_day=True
        ):
            raise ValueError("session start and end must differ")
        return self

    @property
    def start_minutes(self) -> int:
        return _parse_clock(self.start, allow_end_of_day=False)

    @property
    def end_minutes(self) -> int:
        return _parse_clock(self.end, allow_end_of_day=True)

    def contains(self, moment: datetime) -> bool:
        moment = ensure_utc(moment)
        if moment.weekday() not in self.weekdays:
            return False
        minute = moment.hour * 60 + moment.minute
        start, end = self.start_minutes, self.end_minutes
        if start < end:
            return start <= minute < end
        return minute >= start or minute < end


class RiskConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    risk_per_trade_pct: Decimal = Decimal("1.5")
    max_daily_loss_pct: Decimal = Decimal("2")
    max_weekly_loss_pct: Decimal = Decimal("5")
    max_concurrent_positions: int = Field(default=2, ge=1)
    min_rr: Decimal = Decimal("2")
    require_stop_loss: bool = True
    forbid_averaging_down: bool = True
    forbid_martingale: bool = True
    forbid_size_increase_after_losses: bool = True
    max_consecutive_losses: int = Field(default=3, ge=1)
    max_data_age_seconds: int = Field(default=60, ge=0)
    max_total_exposure_pct: Decimal = Decimal("1000")
    max_correlated_positions: int = Field(default=1, ge=0)
    correlation_groups: dict[str, tuple[str, ...]] = Field(default_factory=dict)
    max_drawdown_pct: Decimal = Decimal("20")
    min_liquidation_distance_multiple: Decimal = Decimal("2")
    margin_buffer_pct: Decimal = Decimal("20")
    trading_sessions: tuple[SessionWindow, ...] = ()
    news_filter_enabled: bool = False
    news_window_minutes: int = Field(default=30, ge=0, le=1440)
    news_min_impact: str = "High"

    @field_validator(
        "risk_per_trade_pct",
        "max_daily_loss_pct",
        "max_weekly_loss_pct",
        "min_rr",
        "max_total_exposure_pct",
        "max_drawdown_pct",
        "min_liquidation_distance_multiple",
        "margin_buffer_pct",
    )
    @classmethod
    def _decimal_fields(cls, value: object) -> Decimal:
        return Decimal(str(value))

    @field_validator("news_min_impact")
    @classmethod
    def _validate_news_impact(cls, value: object) -> str:
        text = str(value or "").strip().title()
        if text not in {"Low", "Medium", "High"}:
            raise ValueError("news_min_impact must be Low, Medium or High")
        return text

    @field_validator("correlation_groups")
    @classmethod
    def _validate_groups(
        cls, value: dict[str, tuple[str, ...]]
    ) -> dict[str, tuple[str, ...]]:
        groups: dict[str, tuple[str, ...]] = {}
        for raw_name, raw_symbols in value.items():
            name = str(raw_name).strip()
            if not name:
                raise ValueError("correlation group name must not be empty")
            symbols = tuple(str(symbol).strip() for symbol in raw_symbols)
            if not symbols or any(not symbol for symbol in symbols):
                raise ValueError(f"correlation group {name!r} must list symbols")
            groups[name] = symbols
        return groups

    @classmethod
    def simple(cls, **overrides: object) -> "RiskConfig":
        """Fixed-fractional profile for producing a measurable backtest sample.

        It sizes every trade at ``risk_per_trade_pct`` of current equity, keeps
        a per-trade stop, resets the daily loss budget at the UTC day boundary
        (the backtester feeds ``realized_pnl_today`` from trade exits on the
        current UTC date), and caps concurrent positions. The progressive
        size-increase-after-loss lock and the hard consecutive-loss counter are
        disabled; only a genuine martingale-style risk increase beyond the
        engine's 20 percent tolerance is blocked. This is a backtesting profile,
        not a relaxation of the live defaults.
        """
        values: dict[str, object] = {
            "risk_per_trade_pct": Decimal("1.0"),
            "max_daily_loss_pct": Decimal("6.0"),
            "max_weekly_loss_pct": Decimal("20.0"),
            "max_concurrent_positions": 3,
            "min_rr": Decimal("1.5"),
            "require_stop_loss": True,
            "forbid_averaging_down": True,
            "forbid_martingale": True,
            "forbid_size_increase_after_losses": False,
            "max_consecutive_losses": 1_000_000,
            "max_drawdown_pct": Decimal("50.0"),
            "max_total_exposure_pct": Decimal("5000"),
            "min_liquidation_distance_multiple": Decimal("2"),
            "margin_buffer_pct": Decimal("20"),
            "trading_sessions": (),
            "news_filter_enabled": False,
        }
        values.update(overrides)
        return cls(**values)

    @model_validator(mode="after")
    def _validate_relationships(self) -> "RiskConfig":
        if not (Decimal("0") < self.risk_per_trade_pct <= Decimal("100")):
            raise ValueError("risk_per_trade_pct must be in (0, 100]")
        if not (Decimal("0") < self.max_daily_loss_pct <= Decimal("100")):
            raise ValueError("max_daily_loss_pct must be in (0, 100]")
        if not (Decimal("0") < self.max_weekly_loss_pct <= Decimal("100")):
            raise ValueError("max_weekly_loss_pct must be in (0, 100]")
        if self.risk_per_trade_pct > self.max_daily_loss_pct:
            raise ValueError("risk_per_trade_pct must not exceed max_daily_loss_pct")
        if self.max_daily_loss_pct > self.max_weekly_loss_pct:
            raise ValueError("max_daily_loss_pct must not exceed max_weekly_loss_pct")
        if self.min_rr <= 0:
            raise ValueError("min_rr must be > 0")
        if not (Decimal("0") < self.max_total_exposure_pct):
            raise ValueError("max_total_exposure_pct must be > 0")
        if not (Decimal("0") < self.max_drawdown_pct <= Decimal("100")):
            raise ValueError("max_drawdown_pct must be in (0, 100]")
        if self.min_liquidation_distance_multiple <= 0:
            raise ValueError("min_liquidation_distance_multiple must be > 0")
        if not (Decimal("0") <= self.margin_buffer_pct <= Decimal("100")):
            raise ValueError("margin_buffer_pct must be in [0, 100]")
        return self

    @property
    def config_hash(self) -> str:
        return stable_hash(self.model_dump(mode="json"))
