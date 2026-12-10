"""HTTP + WebSocket transport for the new Deriv API (D4).

REST base: ``https://api.derivws.com``. REST is used for account discovery and
the short-lived OTP that authenticates a WebSocket session. Market data and
trading use the WebSocket protocol (public for data, demo/real for account
scoped calls).

Security: the bearer token and the OTP embedded in the WebSocket URL are
never included in exception messages, reprs or logs. Only the static public
endpoint and short server error strings are surfaced.
"""
from __future__ import annotations

import json
import time
from typing import Any, Callable, Optional

import requests

from aeigis.adapters.errors import (
    AdapterAuthError,
    DataUnavailableError,
    VenueRequestError,
)
from aeigis.adapters.retry import with_retries

DEFAULT_REST_URL = "https://api.derivws.com"
DEFAULT_PUBLIC_WS_URL = "wss://api.derivws.com/trading/v1/options/ws/public"

_AUTH_CODES = frozenset(
    {
        "InvalidToken",
        "AuthorizationRequired",
        "InvalidAppID",
        "InvalidAppId",
        "Unauthorized",
        "AccessDenied",
    }
)


class DerivApiError(VenueRequestError):
    """Venue-side WebSocket error with the Deriv error code preserved."""

    def __init__(
        self,
        message: str,
        *,
        code: Optional[str] = None,
        status_code: Optional[int] = None,
    ) -> None:
        super().__init__(message, status_code=status_code)
        self.code = code


def _redact_url(url: str) -> str:
    """Strip an OTP query parameter before a URL could reach a message."""
    if "otp=" not in url:
        return url
    head, _, _tail = url.partition("otp=")
    return f"{head}otp=***"


class DerivRestClient:
    """Minimal REST client for accounts + OTP. Token stays in headers only."""

    def __init__(
        self,
        api_token: str,
        app_id: str,
        *,
        base_url: str = DEFAULT_REST_URL,
        timeout: float = 15.0,
        max_retries: int = 3,
        session: Optional[requests.Session] = None,
    ) -> None:
        if not api_token:
            raise AdapterAuthError("DERIV_API_TOKEN is not configured")
        if not app_id:
            raise AdapterAuthError("DERIV_APP_ID is not configured")
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._max_retries = max_retries
        self._session = session or requests.Session()
        self._session.headers.update(
            {
                "Authorization": f"Bearer {api_token}",
                "Deriv-App-ID": app_id,
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
        )

    def __repr__(self) -> str:  # never expose headers/token
        return f"DerivRestClient(base_url={self._base_url!r})"

    def _error_detail(self, response: requests.Response) -> str:
        try:
            body = response.json()
            errors = body.get("errors") or []
            if errors:
                first = errors[0]
                return str(first.get("message") or first.get("code") or "")[:200]
            return str(body.get("message") or "")[:200]
        except Exception:
            return response.text[:200]

    def _request(
        self, method: str, path: str, *, what: str
    ) -> Any:
        def call() -> Any:
            url = f"{self._base_url}{path}"
            try:
                resp = self._session.request(
                    method, url, timeout=self._timeout
                )
            except (requests.ConnectionError, requests.Timeout):
                raise  # with_retries converts transport failures
            if resp.status_code in (401, 403):
                raise AdapterAuthError(
                    f"Deriv rejected credentials (HTTP {resp.status_code}) on {what}"
                )
            if resp.status_code >= 400:
                raise VenueRequestError(
                    f"Deriv HTTP {resp.status_code} on {path}: "
                    f"{self._error_detail(resp)}",
                    status_code=resp.status_code,
                )
            return resp.json()

        return with_retries(
            call, max_retries=self._max_retries, what=f"Deriv {what}"
        )

    def list_accounts(self) -> list[dict[str, Any]]:
        payload = self._request(
            "GET", "/trading/v1/options/accounts", what="accounts"
        )
        return list(payload.get("data") or [])

    def create_otp_url(self, account_id: str) -> str:
        # OTPs are single-use and expire quickly: do not retry a POST here.
        path = f"/trading/v1/options/accounts/{account_id}/otp"
        url = f"{self._base_url}{path}"
        try:
            resp = self._session.post(url, timeout=self._timeout)
        except (
            requests.ConnectionError,
            requests.Timeout,
            ConnectionError,
            TimeoutError,
            OSError,
        ):
            raise DataUnavailableError(
                "network failure requesting Deriv OTP"
            ) from None
        if resp.status_code in (401, 403):
            raise AdapterAuthError(
                f"Deriv rejected credentials (HTTP {resp.status_code}) requesting OTP"
            )
        if resp.status_code >= 400:
            raise VenueRequestError(
                f"Deriv HTTP {resp.status_code} requesting OTP: "
                f"{self._error_detail(resp)}",
                status_code=resp.status_code,
            )
        body = resp.json()
        data = body.get("data") or {}
        ws_url = data.get("url")
        if not ws_url:
            raise VenueRequestError("Deriv OTP response did not contain a URL")
        return str(ws_url)


class DerivWebSocketClient:
    """One-shot WebSocket request helper.

    A fresh connection is opened per request. That keeps the sync interface
    simple and avoids stale OTPs; OTP-authenticated calls mint a new URL each
    time. Subscriptions are intentionally out of scope (polling baseline).
    """

    def __init__(
        self,
        rest: DerivRestClient,
        *,
        public_url: str = DEFAULT_PUBLIC_WS_URL,
        timeout: float = 15.0,
        max_retries: int = 3,
        connector: Optional[Callable[..., Any]] = None,
        sleep: Optional[Callable[[float], None]] = None,
    ) -> None:
        self._rest = rest
        self._public_url = public_url
        self._timeout = timeout
        self._max_retries = max_retries
        self._sleep = sleep or time.sleep
        self._connector = connector
        if self._connector is None:
            from websockets.sync.client import connect as _connect

            self._connector = _connect

    def __repr__(self) -> str:
        return f"DerivWebSocketClient(public_url={self._public_url!r})"

    def url_for(self, *, authenticated: bool, account_id: Optional[str]) -> str:
        if not authenticated:
            return self._public_url
        if not account_id:
            raise AdapterAuthError("account_id is required for authenticated Deriv calls")
        return self._rest.create_otp_url(account_id)

    @staticmethod
    def _venue_error(message: dict[str, Any]) -> DerivApiError:
        error = message.get("error") or {}
        code = str(error.get("code") or "")
        detail = str(error.get("message") or code or "unknown Deriv error")[:300]
        if code in _AUTH_CODES:
            return AdapterAuthError(f"Deriv rejected session ({code}): {detail}")
        return DerivApiError(f"Deriv error {code}: {detail}", code=code)

    def _receive(self, ws: Any, key: str) -> dict[str, Any]:
        deadline = time.monotonic() + self._timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Deriv websocket response timed out")
            raw = ws.recv(timeout=remaining)
            message = json.loads(raw)
            if "error" in message:
                raise self._venue_error(message)
            if message.get("msg_type") == key or key in message:
                return message
            if "echo_req" in message and key in message:
                # Some endpoints reply with a different msg_type but still
                # echo the request and carry the expected payload key.
                return message

    @staticmethod
    def _resolve_request(
        spec: Any, results: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], str]:
        if callable(spec):
            return spec(results)
        payload, key = spec
        return payload, key

    def _sequence_once(
        self,
        requests: list[Any],
        *,
        url: str,
    ) -> list[dict[str, Any]]:
        try:
            try:
                connection = self._connector(
                    url,
                    open_timeout=self._timeout,
                    close_timeout=1,
                )
            except TypeError:
                # Test connectors may accept only the URL.
                connection = self._connector(url)
            with connection as ws:
                responses: list[dict[str, Any]] = []
                for spec in requests:
                    payload, key = self._resolve_request(spec, responses)
                    ws.send(json.dumps(payload))
                    responses.append(self._receive(ws, key))
                return responses
        except (AdapterAuthError, DerivApiError):
            raise
        except (OSError, TimeoutError, ConnectionError) as exc:
            raise DataUnavailableError(
                f"Deriv websocket network failure ({type(exc).__name__})"
            ) from None
        except Exception as exc:  # websockets' own exception hierarchy
            name = type(exc).__name__
            if name.lower().startswith("websocket") or name in {
                "InvalidStatus",
                "InvalidHandshake",
                "InvalidURI",
            }:
                raise DataUnavailableError(
                    f"Deriv websocket failure ({name})"
                ) from None
            raise

    def request(
        self,
        payload: dict[str, Any],
        *,
        key: str,
        authenticated: bool = False,
        account_id: Optional[str] = None,
        retry: bool = True,
    ) -> dict[str, Any]:
        return self.request_sequence(
            [(payload, key)],
            authenticated=authenticated,
            account_id=account_id,
            retry=retry,
        )[0]

    def request_sequence(
        self,
        requests: list[Any],
        *,
        authenticated: bool = False,
        account_id: Optional[str] = None,
        retry: bool = True,
    ) -> list[dict[str, Any]]:
        """Run several requests on one connection.

        Deriv proposal ids are scoped to the WebSocket session, so a
        ``proposal`` must be followed by its ``buy`` on the *same* connection.
        """
        if not requests:
            return []
        url = self.url_for(authenticated=authenticated, account_id=account_id)
        attempts = self._max_retries if retry else 0
        last: Optional[Exception] = None
        for attempt in range(attempts + 1):
            try:
                return self._sequence_once(requests, url=url)
            except DataUnavailableError as exc:
                last = exc
                # An OTP URL is single-use; mint a fresh one on retry.
                if authenticated:
                    url = self.url_for(
                        authenticated=True, account_id=account_id
                    )
            except VenueRequestError as exc:
                retryable = exc.status_code in (429, 500, 502, 503, 504)
                if not retryable or attempt >= attempts:
                    raise
                last = exc
            if attempt < attempts:
                self._sleep(0.25 * (2**attempt))
        assert last is not None
        raise last
