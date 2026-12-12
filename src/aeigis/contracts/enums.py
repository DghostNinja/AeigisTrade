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
    """Fixed timeframe enum (ARCHITECTURE §4.1).

    The full technical-analysis ladder is ordered from fastest to slowest.
    Values stay aligned with the Deriv granularity ladder and pandas offsets.
    """

    M1 = "M1"
    M3 = "M3"
    M5 = "M5"
    M10 = "M10"
    M15 = "M15"
    M30 = "M30"
    H1 = "H1"
    H2 = "H2"
    H4 = "H4"
    H8 = "H8"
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
    def pandas_offset(self) -> str:
        """Pandas offset alias for resampling and date ranges."""
        return _TIMEFRAME_PANDAS[self]

    @property
    def pandas_freq(self) -> str:
        """Alias matching ``pandas.date_range(freq=...)``."""
        return self.pandas_offset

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

    @classmethod
    def from_pandas_offset(cls, offset: str) -> "Timeframe":
        try:
            return _TIMEFRAME_PANDAS_REVERSE[offset]
        except KeyError as exc:
            raise ValueError(f"unsupported pandas timeframe: {offset!r}") from exc


_TIMEFRAME_SECONDS: dict[Timeframe, int] = {
    Timeframe.M1: 60,
    Timeframe.M3: 3 * 60,
    Timeframe.M5: 5 * 60,
    Timeframe.M10: 10 * 60,
    Timeframe.M15: 15 * 60,
    Timeframe.M30: 30 * 60,
    Timeframe.H1: 60 * 60,
    Timeframe.H2: 2 * 60 * 60,
    Timeframe.H4: 4 * 60 * 60,
    Timeframe.H8: 8 * 60 * 60,
    Timeframe.D1: 24 * 60 * 60,
}
_TIMEFRAME_SECONDS_REVERSE: dict[int, Timeframe] = {v: k for k, v in _TIMEFRAME_SECONDS.items()}
_TIMEFRAME_CCXT: dict[Timeframe, str] = {
    Timeframe.M1: "1m",
    Timeframe.M3: "3m",
    Timeframe.M5: "5m",
    Timeframe.M10: "10m",
    Timeframe.M15: "15m",
    Timeframe.M30: "30m",
    Timeframe.H1: "1h",
    Timeframe.H2: "2h",
    Timeframe.H4: "4h",
    Timeframe.H8: "8h",
    Timeframe.D1: "1d",
}
_TIMEFRAME_CCXT_REVERSE: dict[str, Timeframe] = {v: k for k, v in _TIMEFRAME_CCXT.items()}
_TIMEFRAME_PANDAS: dict[Timeframe, str] = {
    Timeframe.M1: "1min",
    Timeframe.M3: "3min",
    Timeframe.M5: "5min",
    Timeframe.M10: "10min",
    Timeframe.M15: "15min",
    Timeframe.M30: "30min",
    Timeframe.H1: "1h",
    Timeframe.H2: "2h",
    Timeframe.H4: "4h",
    Timeframe.H8: "8h",
    Timeframe.D1: "1D",
}
_TIMEFRAME_PANDAS_REVERSE: dict[str, Timeframe] = {v: k for k, v in _TIMEFRAME_PANDAS.items()}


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
