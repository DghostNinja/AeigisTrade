"""Integration: read-only Deriv new-API connectivity (D4).

SKIPS CLEANLY when DERIV_API_TOKEN/DERIV_APP_ID are unset or the network is
unreachable, so the full suite stays green offline. No orders are placed:
only account listing, candles, tickers and symbol specs are read.
"""
from __future__ import annotations

import pytest

from aeigis.adapters.deriv import DerivAdapter
from aeigis.adapters.deriv.client import DerivApiError
from aeigis.adapters.errors import DataUnavailableError
from aeigis.config.settings import load_settings
from aeigis.contracts.enums import Timeframe
from aeigis.data.validation import (
    IssueStatus,
    validate_candle,
    validate_series,
)

pytestmark = [pytest.mark.deriv, pytest.mark.integration]

SETTINGS = load_settings()
requires_credentials = pytest.mark.skipif(
    not SETTINGS.deriv_configured,
    reason="DERIV_API_TOKEN/DERIV_APP_ID not set - skipping live Deriv test",
)

_NETWORK_ERRORS = (DataUnavailableError, ConnectionError, TimeoutError, OSError)


def _network_guard(fn):
    try:
        return fn()
    except DerivApiError as exc:
        if exc.code in {"MarketIsClosed", "MarketClosed"}:
            pytest.skip(f"Deriv market unavailable: {exc.code}")
        raise
    except _NETWORK_ERRORS as exc:
        pytest.skip(f"Deriv network unavailable: {type(exc).__name__}")


@pytest.fixture(scope="module")
def adapter() -> DerivAdapter:
    return DerivAdapter(
        SETTINGS.deriv_api_token or "",
        SETTINGS.deriv_app_id or "",
        account_id=SETTINGS.deriv_account_id,
        demo=SETTINGS.deriv_demo,
        rest_url=SETTINGS.deriv_rest_url,
        public_ws_url=SETTINGS.deriv_public_ws_url,
        timeout=SETTINGS.http_timeout_seconds,
        max_retries=SETTINGS.max_retries,
    )


@requires_credentials
def test_deriv_accounts_and_demo_read(adapter):
    accounts = _network_guard(adapter.list_accounts)
    assert accounts, "Deriv returned no options accounts"
    account = _network_guard(adapter.get_account)
    assert account.account_id
    assert account.currency
    assert account.balance >= 0
    assert account.equity >= 0
    if SETTINGS.deriv_demo:
        assert adapter.is_demo is True
        assert any(a.get("account_type") == "demo" for a in accounts)


@requires_credentials
def test_deriv_forex_candles_connectivity(adapter):
    candles = _network_guard(
        lambda: adapter.get_candles(
            "EUR/USD", Timeframe.M15, count=12, include_forming=False
        )
    )
    assert candles
    assert all(c.venue.value == "DERIV" for c in candles)
    times = [c.open_time for c in candles]
    assert times == sorted(times)
    assert all(c.is_closed for c in candles)
    for candle in candles:
        assert candle.open_time.utcoffset().total_seconds() == 0
        assert int(candle.open_time.timestamp()) % Timeframe.M15.seconds == 0
        assert candle.low <= min(candle.open, candle.close)
        assert candle.high >= max(candle.open, candle.close)
        fails = [
            i
            for i in validate_candle(candle)
            if i.status is IssueStatus.FAIL
        ]
        assert not fails, [str(i) for i in fails]


@requires_credentials
def test_deriv_crypto_candles_connectivity(adapter):
    candles = _network_guard(
        lambda: adapter.get_candles(
            "BTC/USD", Timeframe.M15, count=12, include_forming=False
        )
    )
    assert candles
    assert all(c.is_closed for c in candles)
    issues = validate_series(candles, Timeframe.M15)
    fails = [i for i in issues if i.status is IssueStatus.FAIL]
    assert not fails, [str(i) for i in fails]


@requires_credentials
def test_deriv_tickers_connectivity(adapter):
    for symbol in ("EUR/USD", "BTC/USD"):
        ticker = _network_guard(lambda s=symbol: adapter.get_ticker(s))
        assert ticker.venue.value == "DERIV"
        assert ticker.timestamp.tzinfo is not None
        if ticker.bid is not None and ticker.ask is not None:
            assert ticker.bid <= ticker.ask


@requires_credentials
def test_deriv_symbol_specs_connectivity(adapter):
    for symbol in ("EUR/USD", "BTC/USD"):
        spec = _network_guard(lambda s=symbol: adapter.get_symbol_spec(s))
        assert spec.venue.value == "DERIV"
        assert spec.tick_size > 0
        assert spec.base_asset
        assert spec.quote_asset
        assert spec.specs_verified_at.tzinfo is not None
