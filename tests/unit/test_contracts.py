"""Contract-level validation: UTC, positivity, enum behavior."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec, Ticker
from aeigis.contracts.timestamps import parse_iso_utc

UTC = timezone.utc


def _candle_kwargs(**overrides):
    base = dict(
        symbol="EUR/USD",
        venue=Venue.OANDA,
        timeframe=Timeframe.M15,
        open_time=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        open=Decimal("1.1000"),
        high=Decimal("1.1010"),
        low=Decimal("1.0990"),
        close=Decimal("1.1005"),
        volume=10.0,
        is_closed=True,
    )
    base.update(overrides)
    return base


class TestCandle:
    def test_accepts_valid_candle(self):
        candle = Candle(**_candle_kwargs())
        assert candle.venue is Venue.OANDA
        assert candle.close_time == datetime(2026, 6, 1, 12, 15, tzinfo=UTC)

    def test_rejects_naive_timestamp(self):
        with pytest.raises(ValidationError, match="timezone-aware"):
            Candle(**_candle_kwargs(open_time=datetime(2026, 6, 1, 12, 0)))

    def test_normalizes_non_utc_offset_to_utc(self):
        plus_two = datetime(2026, 6, 1, 14, 0, tzinfo=timezone(timedelta(hours=2)))
        candle = Candle(**_candle_kwargs(open_time=plus_two))
        assert candle.open_time == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
        assert candle.open_time.utcoffset() == timedelta(0)

    @pytest.mark.parametrize("price", ["0", "-1", "0.0"])
    def test_rejects_non_positive_price(self, price):
        with pytest.raises(ValidationError, match="must be > 0"):
            Candle(**_candle_kwargs(open=Decimal(price)))

    def test_rejects_high_below_low(self):
        with pytest.raises(ValidationError, match="high"):
            Candle(**_candle_kwargs(high=Decimal("1.0900"), low=Decimal("1.0950")))

    def test_rejects_negative_volume(self):
        with pytest.raises(ValidationError, match="volume"):
            Candle(**_candle_kwargs(volume=-1.0))

    def test_is_forming_at(self):
        candle = Candle(**_candle_kwargs(is_closed=False))
        assert candle.is_forming_at(datetime(2026, 6, 1, 12, 7, tzinfo=UTC))
        assert not candle.is_forming_at(datetime(2026, 6, 1, 12, 15, tzinfo=UTC))
        assert not candle.is_forming_at(datetime(2026, 6, 1, 11, 59, tzinfo=UTC))


class TestTicker:
    def test_rejects_inverted_book(self):
        with pytest.raises(ValidationError, match="bid"):
            Ticker(
                symbol="BTC/USDT",
                venue=Venue.CCXT,
                bid=Decimal("101"),
                ask=Decimal("100"),
                timestamp=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
            )

    def test_rejects_naive_timestamp(self):
        with pytest.raises(ValidationError, match="timezone-aware"):
            Ticker(
                symbol="BTC/USDT",
                venue=Venue.CCXT,
                timestamp=datetime(2026, 6, 1, 12, 0),
            )

    def test_spread(self):
        t = Ticker(
            symbol="BTC/USDT",
            venue=Venue.CCXT,
            bid=Decimal("100"),
            ask=Decimal("101"),
            timestamp=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        )
        assert t.spread == Decimal("1")


class TestSymbolSpec:
    def test_requires_positive_tick(self):
        with pytest.raises(ValidationError):
            SymbolSpec(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                base_asset="EUR",
                quote_asset="USD",
                tick_size=Decimal("0"),
                currency="USD",
                specs_verified_at=datetime(2026, 6, 1, tzinfo=UTC),
            )

    def test_requires_utc_verification_time(self):
        with pytest.raises(ValidationError, match="timezone-aware"):
            SymbolSpec(
                symbol="EUR/USD",
                venue=Venue.OANDA,
                base_asset="EUR",
                quote_asset="USD",
                tick_size=Decimal("0.0001"),
                currency="USD",
                specs_verified_at=datetime(2026, 6, 1, 12, 0),
            )


class TestTimeframe:
    def test_durations(self):
        assert Timeframe.M1.seconds == 60
        assert Timeframe.M15.seconds == 900
        assert Timeframe.H4.seconds == 14400
        assert Timeframe.D1.seconds == 86400
        assert Timeframe.H4.duration == timedelta(hours=4)

    def test_ccxt_codes_roundtrip(self):
        for tf in Timeframe:
            assert Timeframe.from_ccxt_code(tf.ccxt_code) is tf

    def test_from_seconds(self):
        assert Timeframe.from_seconds(900) is Timeframe.M15
        with pytest.raises(ValueError, match="unsupported"):
            Timeframe.from_seconds(77)

    def test_values_match_full_timeframe_ladder(self):
        assert [tf.value for tf in Timeframe] == [
            "M1",
            "M3",
            "M5",
            "M10",
            "M15",
            "M30",
            "H1",
            "H2",
            "H4",
            "H8",
            "D1",
        ]

    def test_seconds_roundtrip_for_every_ladder_step(self):
        expected = {
            "M1": 60,
            "M3": 180,
            "M5": 300,
            "M10": 600,
            "M15": 900,
            "M30": 1800,
            "H1": 3600,
            "H2": 7200,
            "H4": 14400,
            "H8": 28800,
            "D1": 86400,
        }
        for tf in Timeframe:
            assert tf.seconds == expected[tf.value]
            assert Timeframe.from_seconds(tf.seconds) is tf

    def test_pandas_offset_roundtrip(self):
        for tf in Timeframe:
            assert tf.pandas_freq == tf.pandas_offset
            assert Timeframe.from_pandas_offset(tf.pandas_offset) is tf


class TestTimestampParsing:
    def test_z_suffix(self):
        dt = parse_iso_utc("2026-06-01T12:00:00.000000000Z")
        assert dt == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)

    def test_nanoseconds_truncated(self):
        dt = parse_iso_utc("2026-06-01T12:00:00.123456789Z")
        assert dt.microsecond == 123456

    def test_offset_preserved_as_utc(self):
        dt = parse_iso_utc("2026-06-01T14:00:00+02:00")
        assert dt == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
