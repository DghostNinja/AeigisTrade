"""Offline CCXT adapter tests using an injected fake exchange."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Optional

import pytest

ccxt = pytest.importorskip("ccxt")

from aeigis.adapters.ccxt import CcxtAdapter
from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.timestamps import now_utc

UTC = timezone.utc


class FakeExchange:
    id = "fakeex"

    def __init__(self) -> None:
        self.ohlcv_calls: list[dict] = []
        self._ohlcv: list[list] = []
        self._ticker: dict = {}
        self._markets: dict[str, Any] = {}
        self._ohlcv_errors: list[Exception] = []
        self._ohlcv_script: list[Any] = []

    def script_ohlcv(self, *items: Any) -> None:
        """Queue exceptions/rows consumed per fetch_ohlcv call."""
        self._ohlcv_script.extend(items)

    def set_ohlcv(self, rows: list[list]) -> None:
        self._ohlcv = rows

    def fetch_ohlcv(
        self,
        symbol: str,
        timeframe: str = "1m",
        since: Optional[int] = None,
        limit: Optional[int] = 100,
    ) -> list[list]:
        self.ohlcv_calls.append(
            {"symbol": symbol, "timeframe": timeframe, "since": since, "limit": limit}
        )
        if self._ohlcv_script:
            item = self._ohlcv_script.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return list(self._ohlcv)

    def fetch_ticker(self, symbol: str) -> dict:
        return dict(self._ticker)

    def load_markets(self) -> dict[str, Any]:
        return dict(self._markets)


def make_adapter() -> tuple[CcxtAdapter, FakeExchange]:
    fake = FakeExchange()
    return CcxtAdapter("fakeex", exchange=fake, max_retries=2), fake


def _hour_ms(dt: datetime) -> int:
    return int(dt.timestamp() * 1000)


class TestCcxtCandles:
    def test_normalization_of_historical_rows(self):
        adapter, fake = make_adapter()
        base = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
        fake.set_ohlcv(
            [
                [_hour_ms(base), 100.0, 110.0, 95.0, 105.0, 12.5],
                [_hour_ms(base.replace(hour=9)), 105.0, 115.0, 100.0, 110.0, 13.5],
            ]
        )
        candles = adapter.get_candles("BTC/USDT", Timeframe.H1, count=2)
        assert len(candles) == 2
        first = candles[0]
        assert first.venue is Venue.CCXT
        assert first.symbol == "BTC/USDT"
        assert first.open_time == base
        assert first.open_time.tzinfo is not None
        assert first.open == Decimal("100.0")
        assert first.high == Decimal("110.0")
        assert first.low == Decimal("95.0")
        assert first.close == Decimal("105.0")
        assert first.volume == 12.5
        assert first.is_closed is True  # historical window elapsed
        assert fake.ohlcv_calls[0]["timeframe"] == "1h"

    def test_forming_candle_flagged_and_filterable(self):
        adapter, fake = make_adapter()
        now = now_utc()
        forming_open = now.replace(minute=0, second=0, microsecond=0)
        historical = forming_open - timedelta(hours=1)
        fake.set_ohlcv(
            [
                [_hour_ms(historical), 1.0, 2.0, 0.5, 1.5, 10.0],
                [_hour_ms(forming_open), 1.5, 1.6, 1.4, 1.5, 1.0],
            ]
        )
        with_forming = adapter.get_candles("BTC/USDT", Timeframe.H1, count=5)
        assert len(with_forming) == 2
        forming = [c for c in with_forming if c.is_forming_at(now)]
        assert len(forming) == 1
        assert forming[0].is_closed is False

        without = adapter.get_candles(
            "BTC/USDT", Timeframe.H1, count=5, include_forming=False
        )
        assert len(without) == 1
        assert without[0].is_closed is True

    def test_count_caps_to_most_recent(self):
        adapter, fake = make_adapter()
        base = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
        fake.set_ohlcv(
            [
                [_hour_ms(base.replace(hour=h)), 1.0, 2.0, 0.5, 1.5, 1.0]
                for h in range(6)
            ]
        )
        candles = adapter.get_candles("BTC/USDT", Timeframe.H1, count=3)
        assert len(candles) == 3
        assert candles[-1].open_time.hour == 5

    def test_start_pages_forward(self):
        adapter, fake = make_adapter()
        base = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
        page1 = [
            [_hour_ms(base.replace(hour=h)), 1.0, 2.0, 0.5, 1.5, 1.0]
            for h in range(2)
        ]
        page2 = [
            [_hour_ms(base.replace(hour=h)), 1.0, 2.0, 0.5, 1.5, 1.0]
            for h in range(2, 5)
        ]
        fake.script_ohlcv(page1, page2)
        candles = adapter.get_candles(
            "BTC/USDT",
            Timeframe.H1,
            count=5,
            start=datetime(2026, 6, 1, 0, 0, tzinfo=UTC),
        )
        assert len(candles) == 5
        # ccxt `since` is inclusive ms: next page starts right after last row
        assert fake.ohlcv_calls[1]["since"] == _hour_ms(base.replace(hour=1)) + 1

    def test_empty_response_raises(self):
        adapter, fake = make_adapter()
        fake.set_ohlcv([])
        with pytest.raises(DataUnavailableError, match="no OHLCV"):
            adapter.get_candles("BTC/USDT", Timeframe.H1, count=5)

    def test_end_filters_future_rows(self):
        adapter, fake = make_adapter()
        base = datetime(2026, 6, 1, 0, 0, tzinfo=UTC)
        fake.set_ohlcv(
            [
                [_hour_ms(base.replace(hour=h)), 1.0, 2.0, 0.5, 1.5, 1.0]
                for h in range(4)
            ]
        )
        candles = adapter.get_candles(
            "BTC/USDT",
            Timeframe.H1,
            count=10,
            end=datetime(2026, 6, 1, 2, 0, tzinfo=UTC),
        )
        assert len(candles) == 2  # 00:00 and 01:00 only


class TestCcxtTicker:
    def test_ticker_normalization(self):
        adapter, fake = make_adapter()
        fake._ticker = {
            "symbol": "BTC/USDT",
            "bid": 100.5,
            "ask": 100.6,
            "last": 100.55,
            "timestamp": 1780000000000,
        }
        ticker = adapter.get_ticker("BTC/USDT")
        assert ticker.venue is Venue.CCXT
        assert ticker.bid == Decimal("100.5")
        assert ticker.ask == Decimal("100.6")
        assert ticker.last == Decimal("100.55")
        assert ticker.timestamp == datetime.fromtimestamp(
            1780000000000 / 1000, tz=UTC
        )

    def test_ticker_falls_back_to_close(self):
        adapter, fake = make_adapter()
        fake._ticker = {
            "bid": None,
            "ask": None,
            "last": None,
            "close": 42.0,
            "timestamp": 1780000000000,
        }
        ticker = adapter.get_ticker("BTC/USDT")
        assert ticker.last == Decimal("42.0")


class TestCcxtSpec:
    def test_spot_market_spec(self):
        adapter, fake = make_adapter()
        fake._markets = {
            "BTC/USDT": {
                "id": "BTCUSDT",
                "symbol": "BTC/USDT",
                "base": "BTC",
                "quote": "USDT",
                "type": "spot",
                "spot": True,
                "swap": False,
                "future": False,
                "precision": {"price": 0.01, "amount": 0.000001},
                "limits": {
                    "amount": {"min": 0.00001, "max": 9000.0},
                    "leverage": {"max": None},
                },
                "fees": {"taker": 0.001, "maker": 0.001},
                "contractSize": None,
            }
        }
        spec = adapter.get_symbol_spec("BTC/USDT")
        assert spec.venue is Venue.CCXT
        assert spec.base_asset == "BTC"
        assert spec.quote_asset == "USDT"
        assert spec.tick_size == Decimal("0.01")
        assert spec.volume_step == Decimal("0.000001")
        assert spec.tick_value == Decimal("0.01")  # tick_size * contract_size (1)
        assert spec.min_volume == Decimal("0.00001")
        assert spec.max_volume == Decimal("9000.0")
        assert spec.commission_per_lot == Decimal("0.001")
        assert spec.is_futures is False
        assert spec.currency == "USDT"

    def test_futures_market_spec_with_funding_interval(self):
        adapter, fake = make_adapter()
        fake._markets = {
            "BTC/USDT:USDT": {
                "symbol": "BTC/USDT:USDT",
                "base": "BTC",
                "quote": "USDT",
                "type": "swap",
                "swap": True,
                "contractSize": 1,
                "precision": {"price": 0.1, "amount": 1},
                "limits": {
                    "amount": {"min": 1, "max": 1000},
                    "leverage": {"max": 50},
                },
                "fees": {"taker": 0.0005, "maker": 0.0002},
                "fundingInterval": 28800000,  # ms -> 8h
            }
        }
        spec = adapter.get_symbol_spec("BTC/USDT:USDT")
        assert spec.is_futures is True
        assert spec.leverage == Decimal(50)
        assert spec.funding_interval_hours == 8
        assert spec.contract_size == Decimal(1)
        assert spec.tick_size == Decimal("0.1")
        assert spec.tick_value == Decimal("0.1")  # tick_size * contract_size

    def test_decimal_places_precision_mode(self):
        adapter, fake = make_adapter()
        fake._markets = {
            "ETH/USDT": {
                "symbol": "ETH/USDT",
                "base": "ETH",
                "quote": "USDT",
                "precision": {"price": 2, "amount": 8},
                "limits": {},
                "fees": {},
            }
        }
        spec = adapter.get_symbol_spec("ETH/USDT")
        assert spec.tick_size == Decimal("0.01")
        assert spec.volume_step == Decimal("0.00000001")

    def test_unknown_symbol_raises(self):
        adapter, fake = make_adapter()
        fake._markets = {}
        with pytest.raises(VenueRequestError, match="unknown symbol"):
            adapter.get_symbol_spec("NOPE/USDT")


class TestCcxtErrors:
    def test_network_error_retries_then_succeeds(self, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _s: None)
        adapter, fake = make_adapter()
        base = datetime(2026, 6, 1, 8, 0, tzinfo=UTC)
        rows = [[_hour_ms(base), 1.0, 2.0, 0.5, 1.5, 1.0]]
        fake.script_ohlcv(
            ccxt.NetworkError("boom"),
            ccxt.NetworkError("boom"),
            rows,
        )
        candles = adapter.get_candles("BTC/USDT", Timeframe.H1, count=1)
        assert len(candles) == 1

    def test_network_error_exhaustion(self, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _s: None)
        adapter, fake = make_adapter()
        fake.script_ohlcv(
            ccxt.NetworkError("down"),
            ccxt.NetworkError("down"),
            ccxt.NetworkError("down"),
        )
        with pytest.raises(DataUnavailableError, match="network failure"):
            adapter.get_candles("BTC/USDT", Timeframe.H1, count=1)

    def test_auth_error_not_retried(self):
        adapter, fake = make_adapter()
        fake.script_ohlcv(ccxt.AuthenticationError("bad key"))
        with pytest.raises(AdapterAuthError):
            adapter.get_candles("BTC/USDT", Timeframe.H1, count=1)
        assert len(fake.ohlcv_calls) == 1

    def test_bad_symbol_raises_venue_error(self):
        adapter, fake = make_adapter()
        fake.script_ohlcv(ccxt.BadSymbol("BTC/XYZ"))
        with pytest.raises(VenueRequestError, match="bad symbol"):
            adapter.get_candles("BTC/XYZ", Timeframe.H1, count=1)

    def test_rate_limit_exhaustion(self, monkeypatch):
        from aeigis.adapters.errors import RateLimitError

        monkeypatch.setattr("time.sleep", lambda _s: None)
        adapter, fake = make_adapter()
        fake.script_ohlcv(
            ccxt.RateLimitExceeded("429"),
            ccxt.RateLimitExceeded("429"),
            ccxt.RateLimitExceeded("429"),
        )
        with pytest.raises(RateLimitError):
            adapter.get_candles("BTC/USDT", Timeframe.H1, count=1)

    def test_unknown_exchange_id(self):
        with pytest.raises(VenueRequestError, match="unknown ccxt exchange"):
            CcxtAdapter("not-a-real-exchange")

    def test_credentials_never_in_repr(self):
        adapter = CcxtAdapter("binance", api_key="KEY123", api_secret="SEC456")
        text = repr(adapter)
        assert "KEY123" not in text
        assert "SEC456" not in text
