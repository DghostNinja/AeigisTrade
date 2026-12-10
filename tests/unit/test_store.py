"""SQLite store: round-trip, idempotency, closed-flag monotonicity, queries."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import SymbolSpec, Ticker
from aeigis.data.validation import DataIssue, IssueStatus

UTC = timezone.utc


class TestCandleRoundTrip:
    def test_write_read_equality(self, store, closed_series):
        written = store.upsert_candles(closed_series)
        assert written == len(closed_series)
        read = store.get_candles("EUR/USD", Timeframe.M15)
        assert len(read) == len(closed_series)
        for original, restored in zip(closed_series, read):
            assert restored.open_time == original.open_time
            assert restored.open == original.open  # Decimal preserved exactly
            assert restored.high == original.high
            assert restored.low == original.low
            assert restored.close == original.close
            assert restored.volume == original.volume
            assert restored.is_closed == original.is_closed
            assert restored.venue is Venue.OANDA
            assert restored.timeframe is Timeframe.M15

    def test_count_and_latest(self, store, closed_series):
        store.upsert_candles(closed_series)
        assert store.count_candles("EUR/USD", Timeframe.M15) == 10
        latest = store.get_latest_candle("EUR/USD", Timeframe.M15)
        assert latest is not None
        assert latest.open_time == max(c.open_time for c in closed_series)

    def test_latest_closed_only_skips_forming(
        self, store, make_candle, closed_series
    ):
        store.upsert_candles(closed_series)
        forming = make_candle(
            datetime(2026, 6, 1, 12, 0, tzinfo=UTC), is_closed=False
        )
        store.upsert_candles([forming])
        latest_closed = store.get_latest_candle(
            "EUR/USD", Timeframe.M15, closed_only=True
        )
        assert latest_closed.open_time < forming.open_time
        latest_any = store.get_latest_candle(
            "EUR/USD", Timeframe.M15, closed_only=False
        )
        assert latest_any.open_time == forming.open_time


class TestIdempotency:
    def test_double_write_no_duplicates(self, store, closed_series):
        store.upsert_candles(closed_series)
        store.upsert_candles(closed_series)
        assert store.count_candles("EUR/USD", Timeframe.M15) == 10

    def test_partial_overlap_no_duplicates(self, store, closed_series):
        store.upsert_candles(closed_series)
        store.upsert_candles(closed_series[5:])
        assert store.count_candles("EUR/USD", Timeframe.M15) == 10

    def test_closed_flag_never_downgrades(self, store, make_candle, now):
        closed = make_candle(now - timedelta(minutes=30), is_closed=True)
        store.upsert_candles([closed])
        # Re-ingest same candle mislabeled as forming
        forming = closed.model_copy(update={"is_closed": False})
        store.upsert_candles([forming])
        read = store.get_candles("EUR/USD", Timeframe.M15)
        assert read[0].is_closed is True

    def test_forming_upgrades_to_closed_with_fresh_ohlc(
        self, store, make_candle, now
    ):
        open_time = now - timedelta(minutes=15)
        forming = make_candle(open_time, is_closed=False, close="1.1001")
        store.upsert_candles([forming])
        closed = make_candle(open_time, is_closed=True, close="1.1009")
        store.upsert_candles([closed])
        read = store.get_candles("EUR/USD", Timeframe.M15)
        assert read[0].is_closed is True
        assert read[0].close == Decimal("1.1009")  # OHLC refreshed

    def test_same_candle_updated_values(self, store, make_candle, now):
        open_time = now - timedelta(minutes=15)
        store.upsert_candles([make_candle(open_time, close="1.1001")])
        store.upsert_candles([make_candle(open_time, close="1.1050")])
        read = store.get_candles("EUR/USD", Timeframe.M15)
        assert len(read) == 1
        assert read[0].close == Decimal("1.1050")


class TestQueries:
    def test_range_filter(self, store, make_candle):
        series = [
            make_candle(datetime(2026, 6, 1, 10, 0, tzinfo=UTC) + timedelta(minutes=15 * i))
            for i in range(4)
        ]
        store.upsert_candles(series)
        got = store.get_candles(
            "EUR/USD",
            Timeframe.M15,
            start=datetime(2026, 6, 1, 10, 15, tzinfo=UTC),
            end=datetime(2026, 6, 1, 10, 45, tzinfo=UTC),
        )
        assert [c.open_time for c in got] == [
            datetime(2026, 6, 1, 10, 15, tzinfo=UTC),
            datetime(2026, 6, 1, 10, 30, tzinfo=UTC),
        ]

    def test_closed_only_filter(self, store, make_candle):
        store.upsert_candles(
            [
                make_candle(datetime(2026, 6, 1, 10, 0, tzinfo=UTC), is_closed=True),
                make_candle(datetime(2026, 6, 1, 10, 15, tzinfo=UTC), is_closed=False),
            ]
        )
        closed = store.get_candles("EUR/USD", Timeframe.M15, closed_only=True)
        assert len(closed) == 1
        assert closed[0].is_closed

    def test_venue_filter_separates_sources(self, store, make_candle):
        open_time = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
        store.upsert_candles([make_candle(open_time, venue=Venue.OANDA)])
        store.upsert_candles([make_candle(open_time, venue=Venue.CCXT, symbol="EUR/USD")])
        assert store.count_candles("EUR/USD", Timeframe.M15, venue=Venue.OANDA) == 1
        assert store.count_candles("EUR/USD", Timeframe.M15, venue=Venue.CCXT) == 1
        assert store.count_candles("EUR/USD", Timeframe.M15) == 2

    def test_limit(self, store, make_candle):
        series = [
            make_candle(datetime(2026, 6, 1, 10, 0, tzinfo=UTC) + timedelta(minutes=15 * i))
            for i in range(5)
        ]
        store.upsert_candles(series)
        got = store.get_candles("EUR/USD", Timeframe.M15, limit=2)
        assert len(got) == 2
        assert got[0].open_time == series[0].open_time  # oldest first


class TestInstrumentAndTicker:
    def _spec(self) -> SymbolSpec:
        return SymbolSpec(
            symbol="EUR/USD",
            venue=Venue.OANDA,
            base_asset="EUR",
            quote_asset="USD",
            contract_size=Decimal(1),
            tick_size=Decimal("0.0001"),
            tick_value=Decimal("0.0001"),
            currency="USD",
            min_volume=Decimal(1),
            max_volume=Decimal("100000000"),
            volume_step=Decimal(1),
            leverage=Decimal(20),
            is_futures=False,
            specs_verified_at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        )

    def test_instrument_roundtrip(self, store):
        store.upsert_instrument(self._spec())
        got = store.get_instrument(Venue.OANDA, "EUR/USD")
        assert got is not None
        assert got.tick_size == Decimal("0.0001")
        assert got.leverage == Decimal(20)
        assert got.specs_verified_at == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
        assert got.venue is Venue.OANDA

    def test_instrument_upsert_idempotent(self, store):
        store.upsert_instrument(self._spec())
        updated = self._spec().model_copy(update={"leverage": Decimal(30)})
        store.upsert_instrument(updated)
        got = store.get_instrument("OANDA", "EUR/USD")
        assert got is not None
        assert got.leverage == Decimal(30)

    def test_instrument_missing_returns_none(self, store):
        assert store.get_instrument(Venue.OANDA, "NOPE/USD") is None

    def test_ticker_roundtrip_latest(self, store):
        first = Ticker(
            symbol="BTC/USDT",
            venue=Venue.CCXT,
            bid=Decimal("100"),
            ask=Decimal("101"),
            last=Decimal("100.5"),
            timestamp=datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
        )
        second = Ticker(
            symbol="BTC/USDT",
            venue=Venue.CCXT,
            bid=Decimal("102"),
            ask=Decimal("103"),
            last=Decimal("102.5"),
            timestamp=datetime(2026, 6, 1, 12, 1, tzinfo=UTC),
        )
        store.upsert_ticker(first)
        store.upsert_ticker(second)
        store.upsert_ticker(second)  # idempotent
        got = store.get_latest_ticker("BTC/USDT")
        assert got is not None
        assert got.bid == Decimal("102")
        assert got.timestamp == datetime(2026, 6, 1, 12, 1, tzinfo=UTC)

    def test_ticker_missing_returns_none(self, store):
        assert store.get_latest_ticker("MISSING/USDT") is None


class TestDataQuality:
    def test_record_and_query(self, store):
        issues = [
            DataIssue(
                check_name="gap_detection",
                status=IssueStatus.FAIL,
                detail="1 gap(s)",
                symbol="EUR/USD",
                timeframe="M15",
                window_start=datetime(2026, 6, 1, 10, 0, tzinfo=UTC),
                window_end=datetime(2026, 6, 1, 10, 30, tzinfo=UTC),
            ),
            DataIssue(
                check_name="utc_aware",
                status=IssueStatus.PASS,
                detail="UTC",
                symbol="EUR/USD",
                timeframe="M15",
            ),
        ]
        written = store.record_data_issues(issues, venue=Venue.OANDA)
        assert written == 2
        rows = store.get_data_quality(symbol="EUR/USD")
        assert len(rows) == 2
        fails = store.get_data_quality(status="FAIL")
        assert len(fails) == 1
        assert fails[0]["check_name"] == "gap_detection"
        assert fails[0]["venue"] == "OANDA"
        assert fails[0]["window_start"] == "2026-06-01T10:00:00+00:00"

    def test_query_limit(self, store):
        issues = [
            DataIssue(check_name=f"c{i}", status=IssueStatus.PASS, detail="ok")
            for i in range(5)
        ]
        store.record_data_issues(issues)
        assert len(store.get_data_quality(limit=2)) == 2
