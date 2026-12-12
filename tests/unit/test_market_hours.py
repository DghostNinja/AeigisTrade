"""Deterministic market-hours and candle freshness tests (no network)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aeigis.data.freshness import candle_fresh
from aeigis.sessions.market_hours import (
    MarketHoursConfig,
    instrument_class,
    market_status,
)

UTC = timezone.utc


def _at(year: int, month: int, day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


class TestMarketStatus:
    def test_crypto_is_always_open(self) -> None:
        for moment in (
            _at(2026, 6, 6, 12, 0),  # Saturday
            _at(2026, 6, 7, 3, 0),  # Sunday
            _at(2026, 6, 2, 12, 0),  # Tuesday
        ):
            is_open, reason = market_status("cryBTCUSD", moment)
            assert is_open is True
            assert "24/7" in reason

    def test_crypto_unified_symbol_is_always_open(self) -> None:
        is_open, _ = market_status("BTC/USD", _at(2026, 6, 6, 12, 0))
        assert is_open is True

    def test_forex_closed_on_saturday(self) -> None:
        is_open, reason = market_status("frxEURUSD", _at(2026, 6, 6, 12, 0))
        assert is_open is False
        assert "weekend" in reason

    def test_forex_open_tuesday_midday(self) -> None:
        is_open, _ = market_status("frxEURUSD", _at(2026, 6, 2, 12, 0))
        assert is_open is True

    def test_forex_closed_friday_2300_utc(self) -> None:
        is_open, _ = market_status("frxEURUSD", _at(2026, 6, 5, 23, 0))
        assert is_open is False

    def test_forex_open_until_friday_2200_utc(self) -> None:
        is_open, _ = market_status("frxEURUSD", _at(2026, 6, 5, 21, 59))
        assert is_open is True
        closed, _ = market_status("frxEURUSD", _at(2026, 6, 5, 22, 0))
        assert closed is False

    def test_forex_open_sunday_2300_utc(self) -> None:
        is_open, _ = market_status("frxEURUSD", _at(2026, 6, 7, 23, 0))
        assert is_open is True

    def test_forex_closed_sunday_before_2200_utc(self) -> None:
        is_open, _ = market_status("frxEURUSD", _at(2026, 6, 7, 21, 59))
        assert is_open is False

    def test_metals_and_indices_use_forex_week(self) -> None:
        for symbol in ("frxXAUUSD", "frxXAGUSD", "XAU/USD", "US30/USD"):
            closed, _ = market_status(symbol, _at(2026, 6, 6, 12, 0))
            assert closed is False, symbol
            opened, _ = market_status(symbol, _at(2026, 6, 2, 12, 0))
            assert opened is True, symbol

    def test_unknown_symbols_default_to_forex_week(self) -> None:
        assert instrument_class("ZZZ/USD") == "unknown"
        closed, reason = market_status("ZZZ/USD", _at(2026, 6, 6, 12, 0))
        assert closed is False
        assert "unknown" in reason
        opened, _ = market_status("ZZZ/USD", _at(2026, 6, 2, 12, 0))
        assert opened is True

    def test_weekend_boundaries_are_configurable(self) -> None:
        config = MarketHoursConfig(
            weekend_close_weekday=3,
            weekend_close_hour=20,
            week_open_weekday=4,
            week_open_hour=8,
        )
        assert market_status(
            "frxEURUSD", _at(2026, 6, 4, 19, 59), config=config
        )[0] is True
        assert market_status(
            "frxEURUSD", _at(2026, 6, 4, 20, 0), config=config
        )[0] is False
        assert market_status(
            "frxEURUSD", _at(2026, 6, 5, 7, 59), config=config
        )[0] is False
        assert market_status(
            "frxEURUSD", _at(2026, 6, 5, 8, 0), config=config
        )[0] is True


class TestCandleFresh:
    def test_fresh_candle(self) -> None:
        now = _at(2026, 6, 2, 12, 0)
        ok, reason = candle_fresh(
            now - timedelta(seconds=300), 300, now, tolerance=2.0
        )
        assert ok is True
        assert "within" in reason

    def test_stale_candle(self) -> None:
        now = _at(2026, 6, 2, 12, 0)
        ok, reason = candle_fresh(
            now - timedelta(seconds=900), 300, now, tolerance=2.0
        )
        assert ok is False
        assert "age" in reason and "exceeds" in reason

    def test_gap_in_series_leaves_old_head_stale(self) -> None:
        now = _at(2026, 6, 2, 12, 0)
        last_close = now - timedelta(seconds=3600)
        ok, reason = candle_fresh(last_close, 300, now, tolerance=2.0)
        assert ok is False
        assert "3600" in reason

    def test_missing_candle_is_stale(self) -> None:
        now = _at(2026, 6, 2, 12, 0)
        ok, reason = candle_fresh(None, 300, now)
        assert ok is False
        assert "no closed candle" in reason

    def test_future_candle_is_stale(self) -> None:
        now = _at(2026, 6, 2, 12, 0)
        ok, reason = candle_fresh(now + timedelta(seconds=60), 300, now)
        assert ok is False
        assert "future" in reason

    def test_tolerance_is_configurable(self) -> None:
        now = _at(2026, 6, 2, 12, 0)
        last_close = now - timedelta(seconds=1200)
        assert candle_fresh(last_close, 300, now, tolerance=2.0)[0] is False
        assert candle_fresh(last_close, 300, now, tolerance=4.0)[0] is True
