"""Integration: OANDA v20 connectivity (requires a demo/practice token).

SKIPS CLEANLY when OANDA_API_TOKEN or OANDA_ACCOUNT_ID is unset — the full
suite stays green without credentials. Set both in .env to verify live.
No trading is performed: read-only market data + account endpoints (D1).
"""
from __future__ import annotations

import os

import pytest

from aeigis.adapters.oanda import OandaAdapter
from aeigis.contracts.enums import Timeframe
from aeigis.data.validation import IssueStatus, validate_series

pytestmark = [pytest.mark.oanda, pytest.mark.integration]

TOKEN = os.getenv("OANDA_API_TOKEN", "").strip()
ACCOUNT_ID = os.getenv("OANDA_ACCOUNT_ID", "").strip()

requires_credentials = pytest.mark.skipif(
    not (TOKEN and ACCOUNT_ID),
    reason="OANDA_API_TOKEN/OANDA_ACCOUNT_ID not set — skipping live OANDA test",
)


@pytest.fixture(scope="module")
def adapter() -> OandaAdapter:
    return OandaAdapter(TOKEN, ACCOUNT_ID, max_retries=2)


@requires_credentials
def test_oanda_public_candles_connectivity(adapter):
    candles = adapter.get_candles("EUR/USD", Timeframe.M15, count=10)
    assert len(candles) >= 5
    times = [c.open_time for c in candles]
    assert times == sorted(times)
    for candle in candles:
        assert candle.open_time.utcoffset().total_seconds() == 0
        assert int(candle.open_time.timestamp()) % Timeframe.M15.seconds == 0
        assert candle.open > 0
        assert candle.low <= candle.high
    # At most one forming candle and it must be the last
    forming = [c for c in candles if not c.is_closed]
    assert len(forming) <= 1
    if forming:
        assert forming[0] is candles[-1]


@requires_credentials
def test_oanda_series_validation(adapter):
    from aeigis.contracts.timestamps import now_utc

    candles = adapter.get_candles("EUR/USD", Timeframe.M15, count=10)
    issues = validate_series(candles, Timeframe.M15, now=now_utc())
    fails = [i for i in issues if i.status is IssueStatus.FAIL]
    assert not fails, f"validation failures: {[str(f) for f in fails]}"


@requires_credentials
def test_oanda_ticker_connectivity(adapter):
    ticker = adapter.get_ticker("EUR/USD")
    assert ticker.bid is not None and ticker.ask is not None
    assert ticker.bid <= ticker.ask
    assert ticker.timestamp.tzinfo is not None


@requires_credentials
def test_oanda_account_connectivity(adapter):
    account = adapter.get_account()
    assert account.account_id == ACCOUNT_ID
    assert account.currency
    assert account.equity >= 0
    assert account.balance >= 0


@requires_credentials
def test_oanda_symbol_spec_connectivity(adapter):
    spec = adapter.get_symbol_spec("EUR/USD")
    assert spec.tick_size > 0
    assert spec.base_asset == "EUR"
    assert spec.specs_verified_at.tzinfo is not None
