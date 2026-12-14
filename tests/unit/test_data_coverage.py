"""A truncated candle fetch must stop a research run, not shrink it silently.

A 180 day replay once returned a report where one instrument had zero trades and
every other count had halved, because paging stopped early on a venue hiccup and
nothing validated the series length. These tests pin the guard.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from aeigis.adapters.errors import DataUnavailableError
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec
from aeigis.contracts.timestamps import now_utc
from aeigis.forward.live import LiveDataConfig, fetch_dataset, fetch_symbol_data

SYMBOL = "frxGBPUSD"


def _spec() -> SymbolSpec:
    return SymbolSpec(
        symbol=SYMBOL,
        venue=Venue.DERIV,
        base_asset="GBP",
        quote_asset="USD",
        tick_size=Decimal("0.00001"),
        tick_value=Decimal("1"),
        currency="USD",
        specs_verified_at=now_utc(),
    )


def _candles(symbol: str, timeframe: Timeframe, count: int) -> list[Candle]:
    seconds = timeframe.seconds
    anchor = int(now_utc().timestamp())
    anchor -= anchor % seconds
    return [
        Candle(
            symbol=symbol,
            venue=Venue.DERIV,
            timeframe=timeframe,
            open_time=datetime.fromtimestamp(
                anchor - seconds * (count - index), tz=timezone.utc
            ),
            open=Decimal("1.30000"),
            high=Decimal("1.30010"),
            low=Decimal("1.29990"),
            close=Decimal("1.30005"),
            is_closed=True,
        )
        for index in range(count)
    ]


class StubAdapter:
    """Returns at most ``cap`` bars per call, whatever was asked for."""

    venue = Venue.DERIV

    def __init__(self, cap: int) -> None:
        self.cap = cap

    def get_symbol_spec(self, symbol: str) -> SymbolSpec:
        return _spec()

    def get_candles(self, symbol, timeframe, *, count=None, end=None, include_forming=True):
        return _candles(symbol, timeframe, min(self.cap, count or 100))

    def get_ticker(self, symbol):
        raise DataUnavailableError("no ticker in tests")


def _config(**overrides) -> LiveDataConfig:
    values = {
        "symbol": SYMBOL,
        "venue": Venue.DERIV,
        "h4_count": 200,
        "m15_count": 400,
        "m5_count": 600,
        "page_size": 1400,
    }
    values.update(overrides)
    return LiveDataConfig(**values)


def test_complete_fetch_is_accepted() -> None:
    data = fetch_symbol_data(StubAdapter(10_000), _config(), min_coverage=0.9)
    assert len(data.m5) == 600
    assert len(data.m15) == 400


def test_truncated_fetch_raises_instead_of_returning_short_series() -> None:
    with pytest.raises(DataUnavailableError) as excinfo:
        fetch_symbol_data(StubAdapter(50), _config(), min_coverage=0.9)
    assert SYMBOL in str(excinfo.value)
    assert "truncated" in str(excinfo.value)


def test_dataset_fetch_propagates_the_failure() -> None:
    with pytest.raises(DataUnavailableError):
        fetch_dataset(StubAdapter(50), (_config(),), min_coverage=0.9)


def test_default_stays_lenient_for_live_loops() -> None:
    data = fetch_symbol_data(StubAdapter(50), _config())
    assert len(data.m5) == 50
