"""Integration: real public crypto OHLCV via CCXT (no API keys required).

Proves end-to-end connectivity: exchange -> adapter -> normalized contracts
-> validation. Network is required; no credentials are used (D1).
"""
from __future__ import annotations

from decimal import Decimal

import pytest

ccxt = pytest.importorskip("ccxt")

from aeigis.adapters.ccxt import CcxtAdapter
from aeigis.adapters.errors import DataUnavailableError
from aeigis.contracts.enums import Timeframe
from aeigis.data.validation import IssueStatus, validate_series

pytestmark = pytest.mark.integration

NETWORK_FAILURES = (
    ConnectionError,
    TimeoutError,
    OSError,
    DataUnavailableError,
    ccxt.NetworkError,
    ccxt.ExchangeNotAvailable,
    ccxt.RequestTimeout,
)


def _call(fn, *args, **kwargs):
    """Call a live venue method, skipping the test on network failure."""
    try:
        return fn(*args, **kwargs)
    except NETWORK_FAILURES as exc:
        pytest.skip(
            f"live venue unavailable ({type(exc).__name__}): {exc}"
        )


SYMBOL = "BTC/USDT"
TIMEFRAME = Timeframe.H1
COUNT = 24


@pytest.fixture(scope="module")
def adapter() -> CcxtAdapter:
    return CcxtAdapter("binance", max_retries=2)


def test_public_ohlcv_fetch_and_normalize(adapter):
    candles = _call(adapter.get_candles, SYMBOL, TIMEFRAME, count=COUNT)
    assert 10 <= len(candles) <= COUNT
    assert all(c.symbol == SYMBOL for c in candles)
    assert all(c.venue.value == "CCXT" for c in candles)
    assert all(c.timeframe is TIMEFRAME for c in candles)
    # Chronological order, aligned, positive prices, UTC
    times = [c.open_time for c in candles]
    assert times == sorted(times)
    assert len(set(times)) == len(times)
    for candle in candles:
        assert candle.open_time.utcoffset().total_seconds() == 0
        assert int(candle.open_time.timestamp()) % TIMEFRAME.seconds == 0
        assert candle.low <= min(candle.open, candle.close)
        assert candle.high >= max(candle.open, candle.close)
        assert candle.open > 0
        assert candle.volume >= 0
    # At most one forming candle, always last
    forming = [c for c in candles if not c.is_closed]
    assert len(forming) <= 1
    if forming:
        assert forming[0] is candles[-1]
        assert forming[0].is_closed is False


def test_public_series_passes_validation(adapter):
    from aeigis.contracts.timestamps import now_utc

    candles = _call(adapter.get_candles, SYMBOL, TIMEFRAME, count=COUNT)
    issues = validate_series(candles, TIMEFRAME, now=now_utc())
    fails = [i for i in issues if i.status is IssueStatus.FAIL]
    # Real venue data must be gap-free/aligned over the recent window.
    assert not fails, f"validation failures: {[str(f) for f in fails]}"


def test_include_forming_false_returns_only_closed(adapter):
    from aeigis.contracts.timestamps import now_utc

    now = now_utc()
    candles = _call(
        adapter.get_candles,
        SYMBOL,
        TIMEFRAME,
        count=COUNT,
        include_forming=False,
    )
    assert candles
    assert all(c.is_closed and c.close_time <= now for c in candles)


def test_public_ticker(adapter):
    ticker = _call(adapter.get_ticker, SYMBOL)
    assert ticker.venue.value == "CCXT"
    if ticker.bid is not None and ticker.ask is not None:
        assert ticker.bid <= ticker.ask
    assert ticker.timestamp.tzinfo is not None
    if ticker.last is not None:
        assert ticker.last > 0


def test_symbol_spec(adapter):
    spec = _call(adapter.get_symbol_spec, SYMBOL)
    assert spec.tick_size > 0
    assert spec.base_asset == "BTC"
    assert spec.quote_asset == "USDT"
    assert spec.currency == "USDT"
    assert spec.specs_verified_at.tzinfo is not None
    assert spec.min_volume is None or spec.min_volume > 0


def test_store_roundtrip_with_live_data(adapter, tmp_path):
    """End-to-end: fetch -> SQLite -> read back with zero loss/duplication."""
    from aeigis.data.store import MarketDataStore

    candles = _call(adapter.get_candles, SYMBOL, TIMEFRAME, count=COUNT)
    db_path = tmp_path / "live.db"
    with MarketDataStore(str(db_path)) as store:
        store.upsert_candles(candles)
        store.upsert_candles(candles)  # idempotent
        assert store.count_candles(SYMBOL, TIMEFRAME) == len(candles)
        read_back = store.get_candles(SYMBOL, TIMEFRAME)
        assert len(read_back) == len(candles)
        for original, restored in zip(candles, read_back):
            assert restored.open_time == original.open_time
            assert restored.open == original.open
            assert restored.close == original.close
            assert restored.is_closed == original.is_closed
        spec = _call(adapter.get_symbol_spec, SYMBOL)
        store.upsert_instrument(spec)
        assert store.get_instrument("CCXT", SYMBOL) is not None
