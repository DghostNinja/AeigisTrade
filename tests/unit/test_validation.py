"""Validation: alignment, OHLC invariants, ordering, gaps, closed-flag rules."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Callable

import pytest

from aeigis.adapters.errors import DataValidationError
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle
from aeigis.data.validation import (
    IssueStatus,
    assert_valid,
    closed_only,
    expected_open_times,
    find_gaps,
    is_aligned,
    validate_candle,
    validate_series,
)

UTC = timezone.utc


def _statuses(issues):
    return {i.check_name: i.status for i in issues}


class TestAlignment:
    def test_aligned_timestamp(self):
        assert is_aligned(datetime(2026, 6, 1, 12, 0, tzinfo=UTC), Timeframe.M15)
        assert is_aligned(datetime(2026, 6, 1, 12, 15, tzinfo=UTC), Timeframe.H4) is False

    def test_unaligned_timestamp(self):
        assert not is_aligned(datetime(2026, 6, 1, 12, 7, tzinfo=UTC), Timeframe.M5)
        assert not is_aligned(datetime(2026, 6, 1, 12, 0, 1, tzinfo=UTC), Timeframe.M15)

    def test_expected_open_times(self):
        times = expected_open_times(
            datetime(2026, 6, 1, 12, 0, tzinfo=UTC),
            datetime(2026, 6, 1, 13, 0, tzinfo=UTC),
            Timeframe.M15,
        )
        assert len(times) == 4
        assert times[0] == datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
        assert times[-1] == datetime(2026, 6, 1, 12, 45, tzinfo=UTC)


class TestValidateCandle:
    def test_valid_candle_passes(self, make_candle, now):
        issues = validate_candle(make_candle(now - timedelta(minutes=15)), now=now)
        assert all(i.status is IssueStatus.PASS for i in issues)

    def test_unaligned_open_time_fails(self, make_candle, now):
        bad_open = now - timedelta(minutes=15, seconds=-7)  # 11:45:07
        issues = validate_candle(make_candle(bad_open), now=now)
        assert _statuses(issues)["timeframe_alignment"] is IssueStatus.FAIL

    def test_high_below_open_fails(self, make_candle, now):
        candle = make_candle(
            now - timedelta(minutes=30),
            open_="1.1000",
            high="1.0995",  # >= low, < open: contract allows, validation catches
            low="1.0990",
            close="1.0992",
        )
        issues = validate_candle(candle, now=now)
        assert _statuses(issues)["ohlc_invariant"] is IssueStatus.FAIL

    def test_low_above_close_fails(self, make_candle, now):
        candle = make_candle(
            now - timedelta(minutes=30),
            open_="1.1000",
            high="1.1010",
            low="1.1002",
            close="1.1005",
        )
        issues = validate_candle(candle, now=now)
        assert _statuses(issues)["ohlc_invariant"] is IssueStatus.FAIL

    def test_future_closed_flag_fails(self, make_candle, now):
        forming = make_candle(now, is_closed=True)  # opens at 12:00, closes 12:15 > now
        issues = validate_candle(forming, now=now)
        assert _statuses(issues)["closed_flag"] is IssueStatus.FAIL

    def test_elapsed_but_forming_flag_warns(self, make_candle, now):
        stale_flag = make_candle(now - timedelta(minutes=30), is_closed=False)
        issues = validate_candle(stale_flag, now=now)
        assert _statuses(issues)["closed_flag"] is IssueStatus.WARN

    def test_naive_now_rejected(self, make_candle):
        candle = make_candle(datetime(2026, 6, 1, 12, 0, tzinfo=UTC))
        with pytest.raises(ValueError, match="timezone-aware"):
            validate_candle(candle, now=datetime(2026, 6, 1, 12, 0))


class TestValidateSeries:
    def test_sorted_unique_series_passes(self, closed_series, now):
        issues = validate_series(closed_series, Timeframe.M15, now=now)
        assert not [i for i in issues if i.status is IssueStatus.FAIL]

    def test_unsorted_fails(self, make_candle, now):
        a = make_candle(now - timedelta(minutes=30))
        b = make_candle(now - timedelta(minutes=15))
        issues = validate_series([a, b][::-1], Timeframe.M15, now=now)
        assert _statuses(issues)["ordering"] is IssueStatus.FAIL

    def test_duplicates_fail(self, make_candle, now):
        a = make_candle(now - timedelta(minutes=30))
        issues = validate_series([a, a], Timeframe.M15, now=now)
        assert _statuses(issues)["duplicates"] is IssueStatus.FAIL

    def test_gap_fails(self, make_candle, now):
        # 10:00, 10:15, then jump to 11:00 (missing 10:30, 10:45)
        series = [
            make_candle(datetime(2026, 6, 1, 10, 0, tzinfo=UTC)),
            make_candle(datetime(2026, 6, 1, 10, 15, tzinfo=UTC)),
            make_candle(datetime(2026, 6, 1, 11, 0, tzinfo=UTC)),
        ]
        issues = validate_series(series, Timeframe.M15, now=now)
        assert _statuses(issues)["gap_detection"] is IssueStatus.FAIL

    def test_wrong_timeframe_member_fails(self, make_candle, now):
        candle = make_candle(now - timedelta(hours=1), timeframe=Timeframe.H1)
        issues = validate_series([candle], Timeframe.M15, now=now)
        assert _statuses(issues)["timeframe_consistency"] is IssueStatus.FAIL

    def test_empty_series_returns_no_issues(self):
        assert validate_series([], Timeframe.M15) == []


class TestGapsAndClosedOnly:
    def test_find_gaps(self, make_candle):
        series = [
            make_candle(datetime(2026, 6, 1, 10, 0, tzinfo=UTC)),
            make_candle(datetime(2026, 6, 1, 10, 30, tzinfo=UTC)),
        ]
        gaps = find_gaps(series)
        assert len(gaps) == 1
        start, end = gaps[0]
        assert start == datetime(2026, 6, 1, 10, 15, tzinfo=UTC)
        assert end == datetime(2026, 6, 1, 10, 30, tzinfo=UTC)

    def test_find_gaps_needs_two(self, make_candle):
        assert find_gaps([make_candle(datetime(2026, 6, 1, 10, 0, tzinfo=UTC))]) == []

    def test_closed_only_drops_forming(self, make_candle, now):
        closed = make_candle(now - timedelta(minutes=15), is_closed=True)
        forming = make_candle(now, is_closed=True)  # mislabeled forming candle
        result = closed_only([closed, forming], now)
        assert result == [closed]


class TestAssertValid:
    def test_raises_on_fail(self, make_candle, now):
        bad = make_candle(datetime(2026, 6, 1, 10, 7, tzinfo=UTC))
        issues = validate_candle(bad, now=now)
        with pytest.raises(DataValidationError):
            assert_valid(issues)

    def test_passes_on_all_pass(self, closed_series, now):
        issues = validate_series(closed_series, Timeframe.M15, now=now)
        assert_valid(issues)
