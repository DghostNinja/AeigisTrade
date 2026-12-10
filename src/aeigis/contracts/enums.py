"""Enums shared by every contract (ARCHITECTURE §4)."""
from __future__ import annotations

from datetime import timedelta
from enum import Enum


class Venue(str, Enum):
    """Where data comes from. MT5 reserved for a later phase (D1)."""

    MT5 = "MT5"
    OANDA = "OANDA"
    CCXT = "CCXT"
    DERIV = "DERIV"


class Timeframe(str, Enum):
    """Fixed timeframe enum (ARCHITECTURE §4.1). Values match OANDA granularities."""

    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"

    @property
    def duration(self) -> timedelta:
        return timedelta(seconds=self.seconds)

    @property
    def seconds(self) -> int:
        return _TIMEFRAME_SECONDS[self]

    @property
    def ccxt_code(self) -> str:
        return _TIMEFRAME_CCXT[self]

    @property
    def minutes(self) -> int:
        return self.seconds // 60

    @classmethod
    def from_ccxt_code(cls, code: str) -> "Timeframe":
        try:
            return _TIMEFRAME_CCXT_REVERSE[code]
        except KeyError as exc:
            raise ValueError(f"unsupported ccxt timeframe: {code!r}") from exc

    @classmethod
    def from_seconds(cls, seconds: int) -> "Timeframe":
        try:
            return _TIMEFRAME_SECONDS_REVERSE[seconds]
        except KeyError as exc:
            raise ValueError(f"unsupported timeframe seconds: {seconds!r}") from exc


_TIMEFRAME_SECONDS: dict[Timeframe, int] = {
    Timeframe.M1: 60,
    Timeframe.M5: 5 * 60,
    Timeframe.M15: 15 * 60,
    Timeframe.H1: 60 * 60,
    Timeframe.H4: 4 * 60 * 60,
    Timeframe.D1: 24 * 60 * 60,
}
_TIMEFRAME_SECONDS_REVERSE: dict[int, Timeframe] = {v: k for k, v in _TIMEFRAME_SECONDS.items()}
_TIMEFRAME_CCXT: dict[Timeframe, str] = {
    Timeframe.M1: "1m",
    Timeframe.M5: "5m",
    Timeframe.M15: "15m",
    Timeframe.H1: "1h",
    Timeframe.H4: "4h",
    Timeframe.D1: "1d",
}
_TIMEFRAME_CCXT_REVERSE: dict[str, Timeframe] = {v: k for k, v in _TIMEFRAME_CCXT.items()}


class Side(str, Enum):
    LONG = "LONG"
    SHORT = "SHORT"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"


class OrderStatus(str, Enum):
    PENDING = "PENDING"
    ACCEPTED = "ACCEPTED"
    PARTIAL = "PARTIAL"
    FILLED = "FILLED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
