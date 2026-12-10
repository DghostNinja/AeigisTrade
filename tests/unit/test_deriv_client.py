"""Offline tests for the Deriv REST + WebSocket transport (no network)."""
from __future__ import annotations

import json
from typing import Any, Optional

import pytest

from aeigis.adapters.deriv.client import (
    DEFAULT_PUBLIC_WS_URL,
    DerivApiError,
    DerivRestClient,
    DerivWebSocketClient,
)
from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)

TOKEN = "secret-deriv-token"
APP = "app-123"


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
    def __init__(self, responses: Optional[list[Any]] = None) -> None:
        self.headers: dict[str, str] = {}
        self.responses = list(responses or [])
        self.calls: list[tuple[str, str]] = []

    def _next(self):
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def request(self, method: str, url: str, timeout=None):
        self.calls.append((method, url))
        return self._next()

    def post(self, url: str, timeout=None):
        self.calls.append(("POST", url))
        return self._next()


class FakeRest:
    def __init__(self, url: str = "wss://example.invalid/demo?otp=secret-otp"):
        self.url = url
        self.calls: list[str] = []

    def create_otp_url(self, account_id: str) -> str:
        self.calls.append(account_id)
        return self.url


class FakeWS:
    def __init__(self, messages: list[Any]) -> None:
        self.messages = list(messages)
        self.sent: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def send(self, data: str) -> None:
        self.sent.append(json.loads(data))

    def recv(self, timeout=None):
        if not self.messages:
            raise TimeoutError("no message")
        item = self.messages.pop(0)
        if isinstance(item, Exception):
            raise item
        return json.dumps(item)


class FakeConnector:
    def __init__(self, script: list[Any]) -> None:
        self.script = list(script)
        self.urls: list[str] = []

    def __call__(self, url: str, **kwargs: Any):
        self.urls.append(url)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_rest(session: FakeSession) -> DerivRestClient:
    return DerivRestClient(
        TOKEN, APP, session=session, max_retries=1  # type: ignore[arg-type]
    )


class TestRestClient:
    def test_auth_headers_and_accounts(self):
        session = FakeSession(
            [FakeResponse({"data": [{"account_id": "DOT1", "account_type": "demo"}]})]
        )
        rest = make_rest(session)
        assert rest.list_accounts() == [
            {"account_id": "DOT1", "account_type": "demo"}
        ]
        assert session.headers["Authorization"] == f"Bearer {TOKEN}"
        assert session.headers["Deriv-App-ID"] == APP
        assert session.calls[0][0] == "GET"
        assert session.calls[0][1].endswith("/trading/v1/options/accounts")

    def test_401_is_auth_error_without_token(self):
        session = FakeSession([FakeResponse({"errors": []}, 401)])
        rest = make_rest(session)
        with pytest.raises(AdapterAuthError) as exc_info:
            rest.list_accounts()
        assert TOKEN not in str(exc_info.value)
        assert "Bearer" not in str(exc_info.value)

    def test_500_retries_then_succeeds(self, monkeypatch):
        monkeypatch.setattr("time.sleep", lambda _s: None)
        session = FakeSession(
            [
                FakeResponse({"errors": []}, 500),
                FakeResponse({"data": []}, 200),
            ]
        )
        rest = make_rest(session)
        assert rest.list_accounts() == []
        assert len(session.calls) == 2

    def test_404_fails_fast(self):
        session = FakeSession([FakeResponse({"errors": []}, 404)])
        rest = make_rest(session)
        with pytest.raises(VenueRequestError) as exc_info:
            rest.list_accounts()
        assert exc_info.value.status_code == 404
        assert len(session.calls) == 1

    def test_otp_returns_ready_url(self):
        session = FakeSession(
            [FakeResponse({"data": {"url": "wss://x/demo?otp=abc"}})]
        )
        rest = make_rest(session)
        assert rest.create_otp_url("DOT1") == "wss://x/demo?otp=abc"
        assert session.calls[0] == (
            "POST",
            "https://api.derivws.com/trading/v1/options/accounts/DOT1/otp",
        )

    def test_otp_missing_url_raises(self):
        session = FakeSession([FakeResponse({"data": {}})])
        rest = make_rest(session)
        with pytest.raises(VenueRequestError, match="did not contain a URL"):
            rest.create_otp_url("DOT1")

    def test_otp_401_is_auth_error(self):
        session = FakeSession([FakeResponse({"errors": []}, 401)])
        rest = make_rest(session)
        with pytest.raises(AdapterAuthError):
            rest.create_otp_url("DOT1")

    def test_otp_network_error_is_data_unavailable(self):
        session = FakeSession([ConnectionError("down")])
        rest = make_rest(session)
        with pytest.raises(DataUnavailableError, match="OTP"):
            rest.create_otp_url("DOT1")

    def test_repr_hides_token(self):
        rest = make_rest(FakeSession())
        assert TOKEN not in repr(rest)


class TestWebSocketClient:
    def _client(self, connector: FakeConnector, rest: Optional[FakeRest] = None):
        return DerivWebSocketClient(
            rest or FakeRest(),  # type: ignore[arg-type]
            connector=connector,
            timeout=1,
            max_retries=1,
            sleep=lambda _s: None,
        )

    def test_public_request_returns_matching_message(self):
        connector = FakeConnector(
            [FakeWS([{"msg_type": "candles", "candles": [{"epoch": 1}]}])]
        )
        client = self._client(connector)
        response = client.request(
            {"ticks_history": "frxEURUSD"}, key="candles"
        )
        assert response["candles"] == [{"epoch": 1}]
        assert connector.urls == [DEFAULT_PUBLIC_WS_URL]
        assert connector.script == []

    def test_authenticated_uses_otp_url(self):
        rest = FakeRest("wss://example.invalid/demo?otp=secret-otp")
        connector = FakeConnector([FakeWS([{"msg_type": "balance", "balance": {}}])])
        client = self._client(connector, rest)
        client.request(
            {"balance": 1},
            key="balance",
            authenticated=True,
            account_id="DOT1",
        )
        assert rest.calls == ["DOT1"]
        assert connector.urls == ["wss://example.invalid/demo?otp=secret-otp"]

    def test_authenticated_requires_account_id(self):
        client = self._client(FakeConnector([]))
        with pytest.raises(AdapterAuthError, match="account_id"):
            client.request({"balance": 1}, key="balance", authenticated=True)

    def test_venue_error_preserves_code(self):
        connector = FakeConnector(
            [
                FakeWS(
                    [
                        {
                            "error": {
                                "code": "ContractBuyValidationError",
                                "message": "not allowed",
                            }
                        }
                    ]
                )
            ]
        )
        client = self._client(connector)
        with pytest.raises(DerivApiError) as exc_info:
            client.request({"buy": "x"}, key="buy", retry=False)
        assert exc_info.value.code == "ContractBuyValidationError"

    def test_auth_error_code_maps_to_auth_error(self):
        connector = FakeConnector(
            [FakeWS([{"error": {"code": "InvalidToken", "message": "bad"}}])]
        )
        client = self._client(connector)
        with pytest.raises(AdapterAuthError):
            client.request({"balance": 1}, key="balance", retry=False)

    def test_socket_timeout_becomes_data_unavailable(self):
        connector = FakeConnector([FakeWS([])])
        client = self._client(connector)
        with pytest.raises(DataUnavailableError, match="network failure"):
            client.request({"ticks": "frxEURUSD"}, key="tick", retry=False)

    def test_authenticated_network_retry_mints_new_otp(self):
        rest = FakeRest()
        connector = FakeConnector(
            [OSError("boom"), FakeWS([{"msg_type": "balance", "balance": {}}])]
        )
        client = self._client(connector, rest)
        response = client.request(
            {"balance": 1},
            key="balance",
            authenticated=True,
            account_id="DOT1",
        )
        assert response["balance"] == {}
        assert rest.calls == ["DOT1", "DOT1"]  # OTP is single-use

    def test_network_error_message_never_contains_otp(self):
        connector = FakeConnector([OSError("wss://x?otp=secret-otp")])
        client = self._client(connector)
        with pytest.raises(DataUnavailableError) as exc_info:
            client.request(
                {"balance": 1},
                key="balance",
                authenticated=True,
                account_id="DOT1",
                retry=False,
            )
        assert "otp=" not in str(exc_info.value)
        assert "secret-otp" not in str(exc_info.value)


class TestRequestSequence:
    def test_proposal_and_buy_share_one_connection(self):
        rest = FakeRest("wss://example.invalid/demo?otp=secret-otp")
        ws = FakeWS(
            [
                {"msg_type": "proposal", "proposal": {"id": "p-1", "ask_price": 1.0}},
                {"msg_type": "buy", "buy": {"contract_id": 9}},
            ]
        )
        connector = FakeConnector([ws])
        client = DerivWebSocketClient(
            rest, connector=connector, timeout=1, max_retries=0  # type: ignore[arg-type]
        )

        def buy_from_proposal(results):
            assert results[0]["proposal"]["id"] == "p-1"
            return {"buy": "p-1", "price": 1.0}, "buy"

        responses = client.request_sequence(
            [({"proposal": 1}, "proposal"), buy_from_proposal],
            authenticated=True,
            account_id="DOT1",
            retry=False,
        )
        assert responses[1]["buy"]["contract_id"] == 9
        assert len(connector.urls) == 1  # one session, one OTP
        assert ws.sent == [
            {"proposal": 1},
            {"buy": "p-1", "price": 1.0},
        ]
