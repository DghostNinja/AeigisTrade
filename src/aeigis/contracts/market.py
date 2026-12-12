"""Market data contracts (ARCHITECTURE §4.1)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.timestamps import ensure_utc


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)


def _positive_decimal(name: str) -> callable:
    def validator(value: object) -> Decimal:
        dec = Decimal(str(value))
        if dec <= 0:
            raise ValueError(f"{name} must be > 0, got {dec}")
        return dec

    return validator


class Candle(_Strict):
    """Normalized OHLCV candle.

    `open_time` is the candle START in UTC, aligned to the venue anchor.
    `is_closed` is False for the live forming candle - downstream engines
    must never treat a forming candle as closed (spec §14.4).
    """

    symbol: str
    venue: Venue
    timeframe: Timeframe
    open_time: datetime
    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: float = 0.0
    is_closed: bool = False
    tick_volume: Optional[int] = None
    real_volume: Optional[float] = None

    @field_validator("open_time")
    @classmethod
    def _open_time_utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @field_validator("open", "high", "low", "close")
    @classmethod
    def _price_positive(cls, value: object) -> Decimal:
        dec = Decimal(str(value))
        if dec <= 0:
            raise ValueError(f"price must be > 0, got {dec}")
        return dec

    @field_validator("volume", "real_volume")
    @classmethod
    def _volume_non_negative(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and value < 0:
            raise ValueError(f"volume must be >= 0, got {value}")
        return value

    @model_validator(mode="after")
    def _high_low_order(self) -> "Candle":
        if self.high < self.low:
            raise ValueError(f"high ({self.high}) < low ({self.low})")
        return self

    @property
    def close_time(self) -> datetime:
        """UTC time at which this candle closes (== next candle's open_time)."""
        return self.open_time + self.timeframe.duration

    def is_forming_at(self, now: datetime) -> bool:
        """True when `now` falls inside this candle's window (it is still live)."""
        now = ensure_utc(now)
        return self.open_time <= now < self.close_time


class Ticker(_Strict):
    """Normalized top-of-book quote snapshot."""

    symbol: str
    venue: Venue
    bid: Optional[Decimal] = None
    ask: Optional[Decimal] = None
    last: Optional[Decimal] = None
    timestamp: datetime

    @field_validator("timestamp")
    @classmethod
    def _ts_utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @field_validator("bid", "ask", "last")
    @classmethod
    def _price_positive(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is not None and Decimal(str(value)) <= 0:
            raise ValueError(f"price must be > 0, got {value}")
        return value

    @model_validator(mode="after")
    def _bid_ask_order(self) -> "Ticker":
        if self.bid is not None and self.ask is not None and self.bid > self.ask:
            raise ValueError(f"bid ({self.bid}) > ask ({self.ask})")
        return self

    @property
    def spread(self) -> Optional[Decimal]:
        if self.bid is None or self.ask is None:
            return None
        return self.ask - self.bid


class SymbolSpec(_Strict):
    """Verified instrument specification - required before any position sizing
    (spec §2, ARCHITECTURE §4.1)."""

    symbol: str
    venue: Venue
    base_asset: str
    quote_asset: str
    contract_size: Decimal = Field(default=Decimal("1"))
    tick_size: Decimal
    tick_value: Decimal = Field(default=Decimal("1"))
    currency: str
    min_volume: Optional[Decimal] = None
    max_volume: Optional[Decimal] = None
    volume_step: Optional[Decimal] = None
    leverage: Optional[Decimal] = None
    spread_typical: Optional[Decimal] = None
    commission_per_lot: Optional[Decimal] = None
    # Per-lot overnight swap charged in account currency, per rollover. A
    # negative value is a credit (for example a positive-carry short).
    swap_long: Optional[Decimal] = None
    swap_short: Optional[Decimal] = None
    # Annualized funding rate for perpetuals/CFDs, as a decimal fraction (for
    # example 0.10 for 10 percent per year). Positive funding means longs pay
    # shorts; the execution model applies it pro rata to the holding period.
    funding_rate_annual: Optional[Decimal] = None
    funding_interval_hours: Optional[int] = None
    is_futures: bool = False
    specs_verified_at: datetime

    @field_validator("specs_verified_at")
    @classmethod
    def _verified_utc(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @field_validator(
        "contract_size", "tick_size", "tick_value", "min_volume", "max_volume",
        "volume_step", "leverage", "spread_typical", "commission_per_lot",
        mode="before",
    )
    @classmethod
    def _decimals_non_negative(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is None:
            return None
        dec = Decimal(str(value))
        if dec < 0:
            raise ValueError(f"must be >= 0, got {dec}")
        return dec

    @field_validator("swap_long", "swap_short", "funding_rate_annual", mode="before")
    @classmethod
    def _decimals_signed(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        return None if value is None else Decimal(str(value))

    @field_validator("funding_interval_hours")
    @classmethod
    def _funding_interval_positive(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and value <= 0:
            raise ValueError(f"funding_interval_hours must be > 0, got {value}")
        return value

    @property
    def swap_long_per_day(self) -> Optional[Decimal]:
        """Per-lot overnight swap for a long position (account currency)."""
        return self.swap_long

    @property
    def swap_short_per_day(self) -> Optional[Decimal]:
        """Per-lot overnight swap for a short position (account currency)."""
        return self.swap_short

    @model_validator(mode="after")
    def _tick_positive(self) -> "SymbolSpec":
        if self.tick_size <= 0:
            raise ValueError(f"tick_size must be > 0, got {self.tick_size}")
        return self
