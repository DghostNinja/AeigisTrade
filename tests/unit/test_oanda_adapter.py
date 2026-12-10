"""Offline OANDA adapter tests: normalization against recorded-style payloads."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

import pytest
import requests

from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)
from aeigis.adapters.oanda import OandaAdapter
from aeigis.contracts.enums import OrderStatus, OrderType, Side, Timeframe, Venue

UTC = timezone.utc
TOKEN = "super-secret-token-do-not-log"


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class FakeSession:
    """Scripted session: route by (path substring) -> payload/status."""

    def __init__(self, routes: dict[str, Any]) -> None:
        self.routes = routes
        self.headers: dict[str, str] = {}
        self.calls: list[tuple[str, dict]] = []
        self._queue: list[Any] = []

    def queue(self, *responses: Any) -> None:
        self._queue.extend(responses)

    def get(self, url: str, params: dict | None = None, timeout: float | None = None):
        self.calls.append((url, params or {}))
        if self._queue:
            item = self._queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        for key, payload in self.routes.items():
            if key in url:
                if isinstance(payload, tuple):
                    return FakeResponse(*payload)
                return FakeResponse(payload)
        raise AssertionError(f"unexpected URL: {url}")


def make_adapter(routes: dict[str, Any]) -> tuple[OandaAdapter, FakeSession]:
    session = FakeSession(routes)
    adapter = OandaAdapter(
        TOKEN,
        "test-account-id",
        api_url="https://api-fxpractice.example",
        session=session,  # type: ignore[arg-type]
        max_retries=2,
    )
    return adapter, session


CANDLES_PAYLOAD = {
    "candles": [
        {
            "time": "2026-06-01T11:30:00.000000000Z",
            "volume": 120,
            "complete": True,
            "mid": {"o": "1.1000", "h": "1.1020", "l": "1.0990", "c": "1.1015"},
        },
        {
            "time": "2026-06-01T11:45:00.000000000Z",
            "volume": 80,
            "complete": True,
            "mid": {"o": "1.1015", "h": "1.1030", "l": "1.1010", "c": "1.1025"},
        },
        {
            "time": "2026-06-01T12:00:00.000000000Z",
            "volume": 5,
            "complete": False,
            "mid": {"o": "1.1025", "h": "1.1026", "l": "1.1020", "c": "1.1022"},
        },
    ],
    "granularity": "M15",
}


class TestOandaCandles:
    def test_normalization(self):
        adapter, session = make_adapter({"candles": CANDLES_PAYLOAD})
        candles = adapter.get_candles("EUR/USD", Timeframe.M15, count=3)
        assert len(candles) == 3
        first = candles[0]
        assert first.venue is Venue.OANDA
        assert first.symbol == "EUR/USD"
        assert first.timeframe is Timeframe.M15
        assert first.open_time == datetime(2026, 6, 1, 11, 30, tzinfo=UTC)
        assert first.open == Decimal("1.1000")
        assert first.close == Decimal("1.1015")
        assert first.is_closed is True
        assert candles[-1].is_closed is False  # forming candle flagged correctly
        # URL uses OANDA instrument notation
        url, params = session.calls[0]
        assert "/instruments/EUR_USD/candles" in url
        assert params["granularity"] == "M15"
        assert params["count"] == 3

    def test_include_forming_false_drops_live_candle(self):
        from aeigis.contracts.timestamps import now_utc

        now = now_utc()
        open_minute = (now.minute // 15) * 15
        forming_open = now.replace(minute=open_minute, second=0, microsecond=0)
        payload = {
            "candles": [
                CANDLES_PAYLOAD["candles"][0],  # historical, complete
                {
                    "time": forming_open.isoformat().replace("+00:00", "Z"),
                    "volume": 3,
                    "complete": False,
                    "mid": {"o": "1.1020", "h": "1.1021", "l": "1.1019", "c": "1.1020"},
                },
            ]
        }
        adapter, _ = make_adapter({"candles": payload})
        with_forming = adapter.get_candles("EUR/USD", Timeframe.M15, count=10)
        assert len(with_forming) == 2
        without = adapter.get_candles(
            "EUR/USD", Timeframe.M15, count=10, include_forming=False
        )
        assert len(without) == 1
        assert without[0].open_time == datetime(2026, 6, 1, 11, 30, tzinfo=UTC)

    def test_sorted_oldest_first(self):
        shuffled = {"candles": list(reversed(CANDLES_PAYLOAD["candles"]))}
        adapter, _ = make_adapter({"candles": shuffled})
        candles = adapter.get_candles("EUR/USD", Timeframe.M15, count=3)
        times = [c.open_time for c in candles]
        assert times == sorted(times)

    def test_missing_payload_raises(self):
        adapter, _ = make_adapter({"candles": {"granularity": "M15"}})
        with pytest.raises(DataUnavailableError, match="no candles"):
            adapter.get_candles("EUR/USD", Timeframe.M15, count=3)

    def test_candle_without_prices_skipped_not_fabricated(self):
        payload = {
            "candles": [
                {"time": "2026-06-01T11:30:00.000000000Z", "volume": 9, "complete": True}
            ]
        }
        adapter, _ = make_adapter({"candles": payload})
        with pytest.raises(DataUnavailableError):
            adapter.get_candles("EUR/USD", Timeframe.M15, count=1)


class TestOandaTicker:
    def test_pricing_normalization(self):
        payload = {
            "time": "2026-06-01T12:00:00.123456789Z",
            "prices": [
                {
                    "instrument": "EUR_USD",
                    "time": "2026-06-01T12:00:00.123456789Z",
                    "bids": [{"price": "1.1000", "liquidity": 1000000}],
                    "asks": [{"price": "1.1002", "liquidity": 1000000}],
                    "closeoutBid": "1.0999",
                    "closeoutAsk": "1.1003",
                    "status": "tradeable",
                }
            ],
        }
        adapter, session = make_adapter({"pricing": payload})
        ticker = adapter.get_ticker("EUR/USD")
        assert ticker.venue is Venue.OANDA
        assert ticker.bid == Decimal("1.1000")
        assert ticker.ask == Decimal("1.1002")
        assert ticker.last == Decimal("1.1001")  # midpoint (OANDA has no trade last)
        assert ticker.spread == Decimal("0.0002")
        assert ticker.timestamp == datetime(2026, 6, 1, 12, 0, 0, 123456, tzinfo=UTC)
        url, params = session.calls[0]
        assert "pricing" in url
        assert params["instruments"] == "EUR_USD"

    def test_missing_instrument_raises(self):
        payload = {"time": "2026-06-01T12:00:00Z", "prices": []}
        adapter, _ = make_adapter({"pricing": payload})
        with pytest.raises(DataUnavailableError, match="no pricing"):
            adapter.get_ticker("EUR/USD")


class TestOandaSpec:
    def test_instrument_spec(self):
        payload = {
            "instrument": {
                "name": "EUR_USD",
                "type": "CURRENCY",
                "pipLocation": -4,
                "displayPrecision": 5,
                "tradeUnitsPrecision": 0,
                "minimumTradeSize": "1",
                "maximumOrderUnits": "100000000",
                "marginRate": "0.05",
            }
        }
        adapter, _ = make_adapter({"/instruments/EUR_USD": payload})
        spec = adapter.get_symbol_spec("EUR/USD")
        assert spec.venue is Venue.OANDA
        assert spec.base_asset == "EUR"
        assert spec.quote_asset == "USD"
        assert spec.tick_size == Decimal("0.0001")
        assert spec.tick_value == Decimal("0.0001")
        assert spec.volume_step == Decimal(1)  # tradeUnitsPrecision 0 -> whole units
        assert spec.min_volume == Decimal(1)
        assert spec.max_volume == Decimal(100000000)
        assert spec.leverage == Decimal(20)  # 1 / 0.05
        assert spec.is_futures is False
        assert spec.currency == "USD"
        assert spec.specs_verified_at.tzinfo is not None

    def test_fractional_units_precision_sets_step(self):
        payload = {
            "instrument": {
                "name": "BTC_USD",
                "pipLocation": -1,
                "tradeUnitsPrecision": 2,
                "minimumTradeSize": "0.01",
                "maximumOrderUnits": "100",
                "marginRate": "0.5",
            }
        }
        adapter, _ = make_adapter({"/instruments/BTC_USD": payload})
        spec = adapter.get_symbol_spec("BTC/USD")
        assert spec.volume_step == Decimal("0.01")  # 10**-2
        assert spec.tick_size == Decimal("0.1")

    def test_unknown_symbol_payload_raises(self):
        adapter, session = make_adapter({})
        session.queue(FakeResponse({"errorMessage": "not found"}, 404))
        with pytest.raises(VenueRequestError) as exc_info:
            adapter.get_symbol_spec("EUR/USD")
        assert exc_info.value.status_code == 404


class TestOandaAccount:
    def _routes(self) -> dict[str, Any]:
        return {
            "summary": {
                "account": {
                    "id": "test-account-id",
                    "currency": "USD",
                    "balance": "100000.00",
                    "unrealizedPL": "12.50",
                    "NAV": "100012.50",
                    "marginUsed": "500.00",
                    "marginAvailable": "99512.50",
                    "leverage": "20",
                }
            },
            "openTrades": {
                "trades": [
                    {
                        "id": "42",
                        "instrument": "EUR_USD",
                        "price": "1.10000",
                        "openTime": "2026-06-01T09:00:00.000000000Z",
                        "currentUnits": "1000",
                        "unrealizedPL": "5.25",
                        "financing": "-0.12",
                        "stopLossOrder": {"price": "1.09500"},
                        "takeProfitOrder": {"price": "1.11000"},
                        "clientExtensions": {"tag": "smc-1", "comment": "setup"},
                    }
                ]
            },
            "openOrders": {
                "orders": [
                    {
                        "id": "77",
                        "type": "LIMIT",
                        "instrument": "EUR_USD",
                        "units": "-500",
                        "price": "1.10500",
                        "state": "PENDING",
                        "createTime": "2026-06-01T10:00:00.000000000Z",
                    }
                ]
            },
        }

    def test_account_snapshot(self):
        adapter, _ = make_adapter(self._routes())
        account = adapter.get_account()
        assert account.account_id == "test-account-id"
        assert account.currency == "USD"
        assert account.equity == Decimal("100012.50")
        assert account.balance == Decimal("100000.00")
        assert account.margin_used == Decimal("500.00")
        assert account.free_margin == Decimal("99512.50")
        assert account.leverage == Decimal(20)
        assert len(account.open_positions) == 1
        assert len(account.open_orders) == 1

    def test_position_mapping(self):
        adapter, _ = make_adapter(self._routes())
        position = adapter.get_positions()[0]
        assert position.position_id == "42"
        assert position.symbol == "EUR/USD"
        assert position.side is Side.LONG
        assert position.volume == Decimal(1000)
        assert position.entry_price == Decimal("1.10000")
        assert position.current_sl == Decimal("1.09500")
        assert position.current_tp == Decimal("1.11000")
        assert position.open_time == datetime(2026, 6, 1, 9, 0, tzinfo=UTC)
        assert position.swap_accrued == Decimal("-0.12")
        assert position.magic == "smc-1"

    def test_short_position_side(self):
        routes = self._routes()
        routes["openTrades"]["trades"][0]["currentUnits"] = "-1000"
        adapter, _ = make_adapter(routes)
        position = adapter.get_positions()[0]
        assert position.side is Side.SHORT
        assert position.volume == Decimal(1000)

    def test_order_mapping(self):
        adapter, _ = make_adapter(self._routes())
        order = adapter.get_orders()[0]
        assert order.order_id == "77"
        assert order.side is Side.SHORT
        assert order.type is OrderType.LIMIT
        assert order.requested_volume == Decimal(500)
        assert order.status is OrderStatus.PENDING
        assert order.venue is Venue.OANDA
        assert order.submitted_at == datetime(2026, 6, 1, 10, 0, tzinfo=UTC)

    def test_zero_unit_trade_skipped(self):
        routes = self._routes()
        routes["openTrades"]["trades"][0]["currentUnits"] = "0"
        adapter, _ = make_adapter(routes)
        assert adapter.get_positions() == []


class TestOandaErrors:
    def test_401_raises_auth_error_without_leaking_token(self):
        session = FakeSession({})
        adapter = OandaAdapter(
            TOKEN, "acc", session=session, max_retries=0  # type: ignore[arg-type]
        )
        session.routes = {}  # nothing matches -> we queue a 401
        session.queue(FakeResponse({"errorMessage": "invalid token"}, 401))
        with pytest.raises(AdapterAuthError) as exc_info:
            adapter.get_candles("EUR/USD", Timeframe.M15, count=1)
        assert TOKEN not in str(exc_info.value)
        assert "Bearer" not in str(exc_info.value)

    def test_auth_header_set(self):
        adapter, session = make_adapter({})
        assert session.headers["Authorization"] == f"Bearer {TOKEN}"

    def test_500_retries_then_success(self, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _s: None)
        adapter, session = make_adapter({})
        session.queue(
            FakeResponse({"errorMessage": "oops"}, 500),
            FakeResponse({"errorMessage": "oops"}, 503),
            FakeResponse(CANDLES_PAYLOAD, 200),
        )
        candles = adapter.get_candles("EUR/USD", Timeframe.M15, count=3)
        assert len(candles) == 3
        assert len(session.calls) == 3

    def test_500_exhausts_retries(self, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _s: None)
        adapter, session = make_adapter({})
        session.queue(
            FakeResponse({"errorMessage": "oops"}, 500),
            FakeResponse({"errorMessage": "oops"}, 500),
            FakeResponse({"errorMessage": "oops"}, 500),
        )
        with pytest.raises(VenueRequestError):
            adapter.get_candles("EUR/USD", Timeframe.M15, count=3)
        assert len(session.calls) == 3

    def test_429_exhausts_retries_as_rate_limit(self, monkeypatch):
        from aeigis.adapters.errors import RateLimitError

        monkeypatch.setattr("time.sleep", lambda _s: None)
        adapter, session = make_adapter({})
        session.queue(
            FakeResponse({}, 429),
            FakeResponse({}, 429),
            FakeResponse({}, 429),
        )
        with pytest.raises(RateLimitError):
            adapter.get_candles("EUR/USD", Timeframe.M15, count=3)

    def test_404_fails_fast(self):
        adapter, session = make_adapter({})
        session.queue(FakeResponse({"errorMessage": "nope"}, 404))
        with pytest.raises(VenueRequestError) as exc_info:
            adapter.get_candles("EUR/USD", Timeframe.M15, count=1)
        assert exc_info.value.status_code == 404
        assert len(session.calls) == 1  # no retries

    def test_network_failure_becomes_data_unavailable(self, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _s: None)
        adapter, session = make_adapter({})
        session.queue(requests.ConnectionError("down"))
        session.queue(requests.ConnectionError("down"))
        session.queue(requests.ConnectionError("down"))
        with pytest.raises(DataUnavailableError, match="network failure"):
            adapter.get_candles("EUR/USD", Timeframe.M15, count=3)

    def test_missing_token_rejected_at_construction(self):
        with pytest.raises(AdapterAuthError, match="OANDA_API_TOKEN"):
            OandaAdapter("", "acc")
        with pytest.raises(AdapterAuthError, match="OANDA_ACCOUNT_ID"):
            OandaAdapter(TOKEN, "")

    def test_settings_repr_never_contains_token(self):
        from aeigis.config import Settings

        settings = Settings(oanda_api_token=TOKEN, ccxt_api_secret="shh")
        assert TOKEN not in repr(settings)
        assert TOKEN not in str(settings.redacted())
        assert settings.redacted()["oanda_api_token"] == "***"
