"""Shared fixtures for the Phase 2 test suite."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable

import pytest

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle

UTC = timezone.utc

# Fixed reference "now": aligned to M15 so fixtures are deterministic.
NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)


@pytest.fixture
def now() -> datetime:
    return NOW


@pytest.fixture
def make_candle() -> Callable[..., Candle]:
    def _make(
        open_time: datetime,
        *,
        symbol: str = "EUR/USD",
        venue: Venue = Venue.OANDA,
        timeframe: Timeframe = Timeframe.M15,
        open_: str | Decimal = "1.1000",
        high: str | Decimal = "1.1010",
        low: str | Decimal = "1.0990",
        close: str | Decimal = "1.1005",
        volume: float = 100.0,
        is_closed: bool = True,
    ) -> Candle:
        return Candle(
            symbol=symbol,
            venue=venue,
            timeframe=timeframe,
            open_time=open_time,
            open=Decimal(str(open_)),
            high=Decimal(str(high)),
            low=Decimal(str(low)),
            close=Decimal(str(close)),
            volume=volume,
            is_closed=is_closed,
        )

    return _make


@pytest.fixture
def closed_series(
    make_candle: Callable[..., Candle],
) -> list[Candle]:
    """10 M15 candles strictly before NOW, all closed, no gaps."""
    end = NOW  # last candle opens at 11:45, closes at 12:00 == NOW
    candles = []
    for i in range(10, 0, -1):
        open_time = end - timedelta(minutes=15 * i)
        candles.append(make_candle(open_time, is_closed=True))
    return candles


@pytest.fixture
def store(tmp_path):
    from aeigis.data.store import MarketDataStore

    db = tmp_path / "test.db"
    with MarketDataStore(str(db)) as s:
        yield s
