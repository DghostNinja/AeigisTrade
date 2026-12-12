"""Offline Deriv adapter tests with faked REST + WebSocket transports."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Optional

import pytest

from aeigis.adapters.deriv import DerivAdapter
from aeigis.adapters.deriv.adapter import DERIV_GRANULARITY
from aeigis.adapters.deriv.symbols import (
    base_quote,
    from_deriv_symbol,
    to_deriv_symbol,
)
from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.timestamps import now_utc

UTC = timezone.utc
TOKEN = "deriv-super-secret-token"
APP = "12345"

DEMO_ACCOUNT = {
    "account_id": "DOT95426229",
    "balance": "10000.00",
    "currency": "USD",
    "group": "row",
    "status": "active",
    "account_type": "demo",
}
REAL_ACCOUNT = {
    "account_id": "CR1234567",
    "balance": "1.00",
    "currency": "USD",
    "status": "active",
    "account_type": "real",
}


class FakeRest:
    def __init__(self, accounts: Optional[list[dict]] = None) -> None:
        self.accounts = accounts if accounts is not None else [DEMO_ACCOUNT]
        self.otp_calls: list[str] = []
        self.raise_on_accounts: Optional[Exception] = None

    def list_accounts(self) -> list[dict]:
        if self.raise_on_accounts is not None:
            raise self.raise_on_accounts
        return list(self.accounts)

    def create_otp_url(self, account_id: str) -> str:
        self.otp_calls.append(account_id)
        return "wss://example.invalid/demo?otp=super-secret-otp"


class FakeTransport:
    """Scripted request transport keyed by ``(msg_type, authenticated)``."""

    def __init__(self, routes: Optional[dict[Any, Any]] = None) -> None:
        self.routes = routes or {}
        self.calls: list[dict] = []
        self._queues: dict[Any, list[Any]] = {}

    def queue(self, key: str, *items: Any, authenticated: bool = False) -> None:
        self._queues.setdefault((key, authenticated), []).extend(items)

    def request_sequence(
        self,
        requests: list,
        *,
        authenticated: bool = False,
        account_id: Optional[str] = None,
        retry: bool = True,
    ) -> list[dict]:
        results: list[dict] = []
        for spec in requests:
            if callable(spec):
                spec = spec(results)
            payload, key = spec
            results.append(
                self.request(
                    payload,
                    key=key,
                    authenticated=authenticated,
                    account_id=account_id,
                    retry=retry,
                )
            )
        return results

    def request(
        self,
        payload: dict,
        *,
        key: str,
        authenticated: bool = False,
        account_id: Optional[str] = None,
        retry: bool = True,
    ) -> dict:
        self.calls.append(
            {
                "payload": payload,
                "key": key,
                "authenticated": authenticated,
                "account_id": account_id,
            }
        )
        queue = self._queues.get((key, authenticated))
        if queue:
            item = queue.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        route = self.routes.get((key, authenticated), self.routes.get(key))
        if route is None:
            raise AssertionError(f"no route for {key!r} auth={authenticated}")
        if isinstance(route, Exception):
            raise route
        return route


def make_adapter(
    routes: Optional[dict[Any, Any]] = None,
    *,
    accounts: Optional[list[dict]] = None,
    demo: bool = True,
) -> tuple[DerivAdapter, FakeRest, FakeTransport]:
    rest = FakeRest(accounts)
    transport = FakeTransport(routes)
    adapter = DerivAdapter(
        TOKEN,
        APP,
        demo=demo,
        rest_client=rest,  # type: ignore[arg-type]
        transport=transport,  # type: ignore[arg-type]
        max_retries=0,
    )
    return adapter, rest, transport


def _epoch(dt: datetime) -> int:
    return int(dt.timestamp())


class TestSymbolMapping:
    def test_forex_crypto_roundtrip(self):
        assert to_deriv_symbol("EUR/USD") == "frxEURUSD"
        assert to_deriv_symbol("BTC/USD") == "cryBTCUSD"
        assert to_deriv_symbol("frxEURUSD") == "frxEURUSD"
        assert from_deriv_symbol("frxEURUSD") == "EUR/USD"
        assert from_deriv_symbol("cryBTCUSD") == "BTC/USD"
        assert from_deriv_symbol("R_100") == "R_100"
        assert base_quote("frxEURUSD") == ("EUR", "USD")

    def test_empty_symbol_rejected(self):
        with pytest.raises(ValueError):
            to_deriv_symbol("  ")


class TestCandles:
    def _candles_payload(self):
        now = now_utc()
        step = Timeframe.M15.seconds
        current_open = int(now.timestamp()) // step * step
        return {
            "candles": [
                {
                    "epoch": current_open - step,
                    "open": 1.1000,
                    "high": 1.1020,
                    "low": 1.0990,
                    "close": 1.1015,
                },
                {
                    "epoch": current_open,
                    "open": 1.1015,
                    "high": 1.1030,
                    "low": 1.1010,
                    "close": 1.1025,
                },
            ],
            "pip_size": 5,
        }

    def test_forex_candles_normalized_and_forming_flagged(self):
        adapter, _, transport = make_adapter(
            {"candles": self._candles_payload()}
        )
        candles = adapter.get_candles("EUR/USD", Timeframe.M15, count=2)
        assert [c.venue for c in candles] == [Venue.DERIV, Venue.DERIV]
        assert candles[0].is_closed is True
        assert candles[-1].is_closed is False
        assert candles[0].open == Decimal("1.1000")
        assert candles[0].volume == 0.0
        call = transport.calls[0]
        assert call["payload"]["ticks_history"] == "frxEURUSD"
        assert call["payload"]["style"] == "candles"
        assert call["payload"]["granularity"] == 900
        assert call["authenticated"] is False

    def test_crypto_symbol_code(self):
        adapter, _, transport = make_adapter(
            {"candles": self._candles_payload()}
        )
        adapter.get_candles("BTC/USD", Timeframe.M15, count=2)
        assert transport.calls[0]["payload"]["ticks_history"] == "cryBTCUSD"

    def test_include_forming_false_drops_live_bar(self):
        adapter, _, _ = make_adapter({"candles": self._candles_payload()})
        candles = adapter.get_candles(
            "EUR/USD", Timeframe.M15, count=5, include_forming=False
        )
        assert len(candles) == 1
        assert candles[0].is_closed is True

    def test_empty_candles_raise(self):
        adapter, _, _ = make_adapter({"candles": {"candles": []}})
        with pytest.raises(DataUnavailableError, match="no candles"):
            adapter.get_candles("EUR/USD", Timeframe.M15, count=3)

    def test_invalid_candle_raises_not_fabricated(self):
        adapter, _, _ = make_adapter(
            {
                "candles": {
                    "candles": [
                        {
                            "epoch": 1796940000,
                            "open": 1.1,
                            "high": 1.0,
                            "low": 1.2,
                            "close": 1.1,
                        }
                    ]
                }
            }
        )
        with pytest.raises(VenueRequestError):
            adapter.get_candles("EUR/USD", Timeframe.M15, count=1)


class TestTimeframeLadder:
    def test_granularity_map_covers_every_timeframe(self):
        assert set(DERIV_GRANULARITY) == set(Timeframe)
        for timeframe, granularity in DERIV_GRANULARITY.items():
            assert Timeframe.from_seconds(granularity) is timeframe

    @pytest.mark.parametrize(
        "timeframe,granularity",
        [
            (Timeframe.M3, 180),
            (Timeframe.M10, 600),
            (Timeframe.M30, 1800),
            (Timeframe.H2, 7200),
            (Timeframe.H8, 28800),
        ],
    )
    def test_new_timeframes_send_deriv_granularity(
        self, timeframe: Timeframe, granularity: int
    ):
        now = now_utc()
        step = timeframe.seconds
        current_open = int(now.timestamp()) // step * step
        payload = {
            "candles": [
                {
                    "epoch": current_open - step,
                    "open": 1.1,
                    "high": 1.2,
                    "low": 1.0,
                    "close": 1.15,
                },
                {
                    "epoch": current_open,
                    "open": 1.15,
                    "high": 1.25,
                    "low": 1.05,
                    "close": 1.2,
                },
            ]
        }
        adapter, _, transport = make_adapter({"candles": payload})
        candles = adapter.get_candles("EUR/USD", timeframe, count=2)
        assert len(candles) == 2
        assert candles[0].timeframe is timeframe
        assert transport.calls[0]["payload"]["granularity"] == granularity


class TestTicker:
    def test_ticker_normalization(self):
        payload = {
            "tick": {
                "symbol": "cryBTCUSD",
                "bid": 47372.774,
                "ask": 47375.285,
                "quote": 47374.03,
                "epoch": 1796941085,
            }
        }
        adapter, _, transport = make_adapter({"tick": payload})
        ticker = adapter.get_ticker("BTC/USD")
        assert ticker.venue is Venue.DERIV
        assert ticker.bid == Decimal("47372.774")
        assert ticker.ask == Decimal("47375.285")
        assert ticker.last == Decimal("47374.03")
        assert ticker.timestamp == datetime.fromtimestamp(1796941085, tz=UTC)
        assert transport.calls[0]["payload"] == {"ticks": "cryBTCUSD"}

    def test_crossed_quote_falls_back_to_last(self):
        adapter, _, _ = make_adapter(
            {
                "tick": {
                    "tick": {
                        "bid": 2,
                        "ask": 1,
                        "quote": 1.5,
                        "epoch": 1796941085,
                    }
                }
            }
        )
        ticker = adapter.get_ticker("EUR/USD")
        assert ticker.bid == ticker.ask == Decimal("1.5")


class TestSpec:
    def test_spec_from_active_symbols_and_contracts(self):
        active = {
            "active_symbols": [
                {
                    "underlying_symbol": "frxEURUSD",
                    "underlying_symbol_name": "EUR/USD",
                    "market": "forex",
                    "pip_size": 0.0001,
                }
            ]
        }
        contracts = {
            "contracts_for": {
                "available": [{"contract_type": "CALL"}],
                "hit_count": 1,
            }
        }
        adapter, _, _ = make_adapter(
            {"active_symbols": active, "contracts_for": contracts}
        )
        spec = adapter.get_symbol_spec("EUR/USD")
        assert spec.venue is Venue.DERIV
        assert spec.base_asset == "EUR"
        assert spec.quote_asset == "USD"
        assert spec.tick_size == Decimal("0.0001")
        assert spec.min_volume == Decimal("1")
        assert spec.volume_step == Decimal("0.01")
        assert spec.specs_verified_at.tzinfo is not None

    def test_unknown_symbol_raises(self):
        adapter, _, _ = make_adapter({"active_symbols": {"active_symbols": []}})
        with pytest.raises(VenueRequestError, match="unknown Deriv symbol"):
            adapter.get_symbol_spec("NOPE/USD")

    def test_symbol_without_contracts_raises(self):
        active = {
            "active_symbols": [
                {"underlying_symbol": "cryBTCUSD", "pip_size": 0.001}
            ]
        }
        adapter, _, _ = make_adapter(
            {
                "active_symbols": active,
                "contracts_for": {"contracts_for": {"available": []}},
            }
        )
        with pytest.raises(VenueRequestError, match="no tradable contracts"):
            adapter.get_symbol_spec("BTC/USD")


class TestAccount:
    def _routes(self):
        return {
            ("balance", True): {
                "balance": {"balance": 10000.0, "currency": "USD", "loginid": "DOT95426229"}
            },
            ("portfolio", True): {
                "portfolio": {
                    "contracts": [
                        {
                            "contract_id": 123,
                            "contract_type": "MULTUP",
                            "underlying_symbol": "cryBTCUSD",
                            "buy_price": 1.0,
                            "purchase_time": 1796940000,
                            "profit": "0.25",
                        }
                    ]
                }
            },
        }

    def test_discovers_demo_account_and_maps_positions(self):
        adapter, rest, transport = make_adapter(self._routes())
        account = adapter.get_account()
        assert account.account_id == "DOT95426229"
        assert account.currency == "USD"
        assert account.balance == Decimal("10000.0")
        assert account.equity == Decimal("10000.0")
        assert len(account.open_positions) == 1
        position = account.open_positions[0]
        assert position.symbol == "BTC/USD"
        assert position.side is Side.LONG
        assert position.volume == Decimal("1.0")
        assert transport.calls[0]["authenticated"] is True
        assert transport.calls[0]["account_id"] == "DOT95426229"

    def test_demo_mode_refuses_when_only_real_accounts_exist(self):
        adapter, _, _ = make_adapter({}, accounts=[REAL_ACCOUNT], demo=True)
        with pytest.raises(AdapterAuthError, match="no demo account"):
            adapter.get_account()

    def test_get_orders_is_empty_for_options_contracts(self):
        adapter, _, _ = make_adapter(self._routes())
        assert adapter.get_orders() == []


class TestErrorsAndSecrets:
    def test_missing_credentials_rejected(self):
        with pytest.raises(AdapterAuthError, match="DERIV_API_TOKEN"):
            DerivAdapter("", APP)
        with pytest.raises(AdapterAuthError, match="DERIV_APP_ID"):
            DerivAdapter(TOKEN, "")

    def test_repr_never_contains_token(self):
        adapter, _, _ = make_adapter({})
        assert TOKEN not in repr(adapter)
        assert TOKEN not in repr(adapter._rest)

    def test_network_failure_propagates_as_data_unavailable(self):
        adapter, _, transport = make_adapter({"candles": DataUnavailableError("down")})
        with pytest.raises(DataUnavailableError):
            adapter.get_candles("EUR/USD", Timeframe.M15, count=1)
        assert transport.calls


class TestMoreBranches:
    def test_configured_account_must_match_demo_candidates(self):
        adapter, _, _ = make_adapter(
            {}, accounts=[DEMO_ACCOUNT, REAL_ACCOUNT], demo=True
        )
        adapter._account_id = REAL_ACCOUNT["account_id"]
        with pytest.raises(AdapterAuthError, match="not permitted"):
            adapter.resolve_account()

    def test_start_end_window_filters_candles(self):
        now = now_utc()
        step = Timeframe.M15.seconds
        base = int(now.timestamp()) // step * step - 4 * step
        payload = {
            "candles": [
                {
                    "epoch": base + i * step,
                    "open": 1.0,
                    "high": 1.1,
                    "low": 0.9,
                    "close": 1.0,
                }
                for i in range(4)
            ]
        }
        adapter, _, _ = make_adapter({"candles": payload})
        candles = adapter.get_candles(
            "EUR/USD",
            Timeframe.M15,
            count=10,
            start=datetime.fromtimestamp(base + step, tz=UTC),
            end=datetime.fromtimestamp(base + 3 * step, tz=UTC),
        )
        assert len(candles) == 2

    def test_active_symbols_network_failure_propagates_from_spec(self):
        adapter, _, _ = make_adapter(
            {"active_symbols": DataUnavailableError("down")}
        )
        with pytest.raises(DataUnavailableError):
            adapter.get_symbol_spec("EUR/USD")

    def test_metal_symbol_roundtrip(self):
        assert to_deriv_symbol("XAU/USD") == "frxXAUUSD"
        assert from_deriv_symbol("frxXAUUSD") == "XAU/USD"
        assert base_quote("R_100", default_quote="USD") == ("R_100", "USD")
