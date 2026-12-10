"""Hand-computed synthetic candle fixtures for the Phase 3 SMC tests."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Iterable, Sequence

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle
from aeigis.smc import SMCConfig

UTC = timezone.utc
SYMBOL = "EUR/USD"
VENUE = Venue.OANDA

H4_START = datetime(2026, 5, 30, 20, 0, tzinfo=UTC)
M15_START = datetime(2026, 6, 1, 10, 15, tzinfo=UTC)
M5_START = datetime(2026, 6, 1, 11, 15, tzinfo=UTC)
AS_OF = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

Row = tuple[str, str, str, str]


def make_series(
    timeframe: Timeframe,
    rows: Iterable[Row],
    start: datetime,
    *,
    symbol: str = SYMBOL,
) -> list[Candle]:
    return [
        Candle(
            symbol=symbol,
            venue=VENUE,
            timeframe=timeframe,
            open_time=start + timeframe.duration * i,
            open=Decimal(o),
            high=Decimal(h),
            low=Decimal(l),
            close=Decimal(c),
            volume=1.0,
            is_closed=True,
        )
        for i, (o, h, l, c) in enumerate(rows)
    ]


def mirror_rows(rows: Sequence[Row], axis: str = "2.2000") -> list[Row]:
    pivot = Decimal(axis)
    return [
        (
            str(pivot - Decimal(o)),
            str(pivot - Decimal(l)),
            str(pivot - Decimal(h)),
            str(pivot - Decimal(c)),
        )
        for (o, h, l, c) in rows
    ]


H4_BULLISH: list[Row] = [
    ("1.0980", "1.1000", "1.0950", "1.0980"),
    ("1.0980", "1.1050", "1.0970", "1.1030"),
    ("1.1030", "1.1000", "1.0930", "1.0950"),
    ("1.0950", "1.1100", "1.0980", "1.1080"),
    ("1.1080", "1.1050", "1.1000", "1.1020"),
    ("1.1020", "1.1200", "1.1060", "1.1180"),
    ("1.1180", "1.1150", "1.1100", "1.1120"),
    ("1.1120", "1.1250", "1.1160", "1.1230"),
    ("1.1230", "1.1200", "1.1150", "1.1180"),
    ("1.1180", "1.1300", "1.1210", "1.1280"),
]

H4_RANGING: list[Row] = [
    ("1.1000", "1.1050", "1.0950", "1.1000"),
    ("1.1000", "1.1100", "1.0970", "1.1050"),
    ("1.1050", "1.1060", "1.0900", "1.0950"),
    ("1.0950", "1.1150", "1.0920", "1.1100"),
    ("1.1100", "1.1120", "1.1000", "1.1050"),
    ("1.1050", "1.1080", "1.0850", "1.0900"),
    ("1.0900", "1.1000", "1.0880", "1.0950"),
    ("1.0950", "1.1180", "1.0940", "1.1150"),
    ("1.1150", "1.1160", "1.0960", "1.1000"),
    ("1.1000", "1.1020", "1.0870", "1.0920"),
]

M15_BOS: list[Row] = [
    ("1.1000", "1.1010", "1.0990", "1.1000"),
    ("1.1000", "1.1100", "1.0995", "1.1050"),
    ("1.1050", "1.1060", "1.0990", "1.1000"),
    ("1.1000", "1.1200", "1.0998", "1.1180"),
]

M15_LIFECYCLE: list[Row] = M15_BOS + [
    ("1.1180", "1.1080", "1.1030", "1.1050"),
    ("1.1050", "1.1040", "1.0980", "1.1000"),
    ("1.1000", "1.1010", "1.0980", "1.0980"),
]

M15_CHOCH: list[Row] = M15_BOS + [
    ("1.1180", "1.1100", "1.0990", "1.1000"),
    ("1.1000", "1.1050", "1.0980", "1.0995"),
    ("1.0995", "1.1000", "1.0930", "1.0985"),
]

M5_CONFIRM: list[Row] = [
    ("1.1180", "1.1190", "1.1100", "1.1120"),
    ("1.1120", "1.1130", "1.1050", "1.1060"),
    ("1.1060", "1.1070", "1.1010", "1.1050"),
    ("1.1050", "1.1080", "1.1030", "1.1070"),
]


def bullish_h4() -> list[Candle]:
    return make_series(Timeframe.H4, H4_BULLISH, H4_START)


def bearish_h4() -> list[Candle]:
    return make_series(Timeframe.H4, mirror_rows(H4_BULLISH), H4_START)


def ranging_h4() -> list[Candle]:
    return make_series(Timeframe.H4, H4_RANGING, H4_START)


def m15_bos() -> list[Candle]:
    return make_series(Timeframe.M15, M15_BOS, M15_START)


def m15_lifecycle() -> list[Candle]:
    return make_series(Timeframe.M15, M15_LIFECYCLE, M15_START)


def m15_choch() -> list[Candle]:
    return make_series(Timeframe.M15, M15_CHOCH, M15_START)


def m5_confirm() -> list[Candle]:
    return make_series(Timeframe.M5, M5_CONFIRM, M5_START)


def cfg(**overrides) -> SMCConfig:
    values = {"swing_lookback": 1}
    values.update(overrides)
    return SMCConfig(**values)
