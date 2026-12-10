"""Freshness: staleness, gaps, no-data, forming-candle exclusion."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Callable

import pytest

from aeigis.contracts.enums import Timeframe
from aeigis.data.freshness import (
    FreshnessReport,
    StaleDataError,
    assert_fresh,
    check_freshness,
)

UTC = timezone.utc


class TestFreshness:
    def test_fresh_series(self, closed_series, now):
        # Last candle closes exactly at `now` -> age 0
        report = check_freshness(closed_series, Timeframe.M15, now=now)
        assert report.status == "FRESH"
        assert not report.is_stale
        assert report.age_seconds == 0
        assert report.last_closed_close_time == now
        assert not report.has_gaps

    def test_stale_series(self, closed_series, now):
        # Shift series 2 hours into the past
        shift = timedelta(hours=2)
        aged = [
            c.model_copy(update={"open_time": c.open_time - shift})
            for c in closed_series
        ]
        report = check_freshness(aged, Timeframe.M15, now=now)
        assert report.is_stale
        assert report.status == "STALE"
        assert report.age_seconds == pytest.approx(2 * 3600 - 0)
        assert any("old" in r for r in report.reasons)

    def test_boundary_just_fresh(self, make_candle, now):
        # last closed candle closes exactly max_age (3 periods) before now
        last_close = now - timedelta(minutes=45)
        series = [make_candle(last_close - timedelta(minutes=15))]
        report = check_freshness(series, Timeframe.M15, now=now)
        assert not report.is_stale
        assert report.age_seconds == pytest.approx(45 * 60)

    def test_one_second_past_max_age_is_stale(self, make_candle, now):
        last_close = now - timedelta(minutes=45, seconds=1)
        series = [make_candle(last_close - timedelta(minutes=15))]
        report = check_freshness(series, Timeframe.M15, now=now)
        assert report.is_stale

    def test_no_closed_candles_no_data(self, make_candle, now):
        forming = make_candle(now, is_closed=False)
        report = check_freshness([forming], Timeframe.M15, now=now)
        assert report.status == "NO_DATA"
        assert report.is_stale
        assert report.forming_present
        assert not report.is_fresh

    def test_mislabeled_forming_not_counted_as_closed(self, make_candle, now):
        # Venue claims is_closed=True but window has not elapsed: must NOT count.
        lying = make_candle(now, is_closed=True)
        report = check_freshness([lying], Timeframe.M15, now=now)
        assert report.status == "NO_DATA"
        assert report.is_stale

    def test_empty_series_no_data(self, now):
        report = check_freshness([], Timeframe.M15, now=now)
        assert report.status == "NO_DATA"
        assert report.is_stale
        assert report.symbol == ""

    def test_gaps_flagged_but_head_can_still_be_fresh(self, make_candle, now):
        series = [
            make_candle(datetime(2026, 6, 1, 10, 0, tzinfo=UTC)),
            make_candle(datetime(2026, 6, 1, 10, 30, tzinfo=UTC)),  # gap at 10:15
            make_candle(now - timedelta(minutes=15)),  # fresh head
        ]
        report = check_freshness(series, Timeframe.M15, now=now)
        assert report.has_gaps
        assert not report.is_stale
        assert report.status == "FRESH"
        assert any("gap" in r for r in report.reasons)

    def test_wrong_timeframe_rows_ignored(self, make_candle, now):
        h1 = make_candle(now - timedelta(hours=2), timeframe=Timeframe.H1)
        report = check_freshness([h1], Timeframe.M15, now=now)
        assert report.status == "NO_DATA"

    def test_invalid_max_age_periods(self, closed_series, now):
        with pytest.raises(ValueError, match="max_age_periods"):
            check_freshness(closed_series, Timeframe.M15, now=now, max_age_periods=0)

    def test_future_close_time_clock_skew(self, make_candle, now):
        # open in the past but window not elapsed: close_time lands after now
        future = make_candle(now - timedelta(minutes=5), is_closed=True)
        report = check_freshness([future], Timeframe.M15, now=now)
        assert report.is_stale
        assert any("future" in r for r in report.reasons)


class TestAssertFresh:
    def test_raises_on_stale(self, make_candle, now):
        old = make_candle(datetime(2026, 6, 1, 6, 0, tzinfo=UTC))
        report = check_freshness([old], Timeframe.M15, now=now)
        with pytest.raises(StaleDataError):
            assert_fresh(report)

    def test_passes_on_fresh(self, closed_series, now):
        report = check_freshness(closed_series, Timeframe.M15, now=now)
        assert_fresh(report)

    def test_report_is_fresh_property(self, closed_series, now):
        report = check_freshness(closed_series, Timeframe.M15, now=now)
        assert isinstance(report, FreshnessReport)
        assert report.is_fresh is True
