"""Data validation: OHLC invariants, UTC enforcement, timeframe alignment,
series ordering, gap detection, closed-candle rules (spec §12, §14).

`validate_*` functions return DataIssue records (never raise on bad venue
data) so findings can be persisted to the data_quality table and traded on
fail-safely. `assert_valid` is the strict entry point for ingestion.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Iterable, Sequence

from aeigis.adapters.errors import DataValidationError
from aeigis.contracts.enums import Timeframe
from aeigis.contracts.market import Candle
from aeigis.contracts.timestamps import ensure_utc


class IssueStatus(str, Enum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


@dataclass(frozen=True)
class DataIssue:
    check_name: str
    status: IssueStatus
    detail: str
    symbol: str | None = None
    timeframe: str | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None

    def __str__(self) -> str:
        return f"[{self.status.value}] {self.check_name}: {self.detail}"


def is_aligned(open_time: datetime, timeframe: Timeframe) -> bool:
    """Candle open_time must sit exactly on the timeframe grid (UTC epoch)."""
    open_time = ensure_utc(open_time)
    if open_time.microsecond != 0:
        return False
    return int(open_time.timestamp()) % timeframe.seconds == 0


def expected_open_times(
    start: datetime, end: datetime, timeframe: Timeframe
) -> list[datetime]:
    """All aligned open_times in [start, end)."""
    start = ensure_utc(start)
    end = ensure_utc(end)
    step = timeframe.seconds
    first = int(start.timestamp()) // step * step
    times: list[datetime] = []
    ts = first
    while ts < end.timestamp():
        if ts >= start.timestamp():
            times.append(datetime.fromtimestamp(ts, tz=timezone.utc))
        ts += step
    return times


def find_gaps(candles: Sequence[Candle]) -> list[tuple[datetime, datetime]]:
    """Missing windows between first and last candle (each as [start, end))."""
    if len(candles) < 2:
        return []
    ordered = sorted(candles, key=lambda c: c.open_time)
    step = ordered[0].timeframe.seconds
    gaps: list[tuple[datetime, datetime]] = []
    for prev, cur in zip(ordered, ordered[1:]):
        expected_next = prev.open_time.timestamp() + step
        actual = cur.open_time.timestamp()
        if actual > expected_next:
            gaps.append(
                (
                    datetime.fromtimestamp(expected_next, tz=timezone.utc),
                    cur.open_time,
                )
            )
    return gaps


def validate_candle(
    candle: Candle, *, now: datetime | None = None
) -> list[DataIssue]:
    """Per-candle checks: alignment, OHLC invariants, closed-flag honesty."""
    issues: list[DataIssue] = []
    common = dict(
        symbol=candle.symbol,
        timeframe=candle.timeframe.value,
        window_start=candle.open_time,
        window_end=candle.close_time,
    )

    if candle.open_time.tzinfo is None or candle.open_time.utcoffset() is None:
        issues.append(
            DataIssue("utc_aware", IssueStatus.FAIL, "naive timestamp", **common)
        )
    elif candle.open_time.utcoffset().total_seconds() != 0:
        issues.append(
            DataIssue(
                "utc_aware",
                IssueStatus.FAIL,
                f"non-UTC offset {candle.open_time.utcoffset()}",
                **common,
            )
        )
    else:
        issues.append(DataIssue("utc_aware", IssueStatus.PASS, "UTC", **common))

    if is_aligned(candle.open_time, candle.timeframe):
        issues.append(
            DataIssue("timeframe_alignment", IssueStatus.PASS, "aligned", **common)
        )
    else:
        issues.append(
            DataIssue(
                "timeframe_alignment",
                IssueStatus.FAIL,
                f"{candle.open_time.isoformat()} not aligned to {candle.timeframe.value}",
                **common,
            )
        )

    # OHLC invariants (contract enforces positivity + high>=low; these catch
    # wick violations like high < open).
    if candle.high < max(candle.open, candle.close):
        issues.append(
            DataIssue(
                "ohlc_invariant",
                IssueStatus.FAIL,
                f"high {candle.high} < max(open {candle.open}, close {candle.close})",
                **common,
            )
        )
    elif candle.low > min(candle.open, candle.close):
        issues.append(
            DataIssue(
                "ohlc_invariant",
                IssueStatus.FAIL,
                f"low {candle.low} > min(open {candle.open}, close {candle.close})",
                **common,
            )
        )
    else:
        issues.append(DataIssue("ohlc_invariant", IssueStatus.PASS, "ok", **common))

    if candle.volume < 0:
        issues.append(
            DataIssue("volume_non_negative", IssueStatus.FAIL, "negative volume", **common)
        )

    # Closed-flag honesty: a candle may only be marked closed once its window
    # has elapsed. The forming candle must never claim to be closed (§14.4).
    as_of = ensure_utc(now) if now is not None else None
    if as_of is not None:
        if candle.is_closed and candle.close_time > as_of:
            issues.append(
                DataIssue(
                    "closed_flag",
                    IssueStatus.FAIL,
                    f"marked closed but closes at {candle.close_time.isoformat()} > now",
                    **common,
                )
            )
        elif not candle.is_closed and candle.close_time <= as_of:
            issues.append(
                DataIssue(
                    "closed_flag",
                    IssueStatus.WARN,
                    "window elapsed but still flagged forming (venue lag?)",
                    **common,
                )
            )
        else:
            issues.append(DataIssue("closed_flag", IssueStatus.PASS, "ok", **common))

    return issues


def validate_series(
    candles: Sequence[Candle],
    timeframe: Timeframe,
    *,
    now: datetime | None = None,
) -> list[DataIssue]:
    """Series checks: ordering, duplicates, gaps, per-candle rules."""
    issues: list[DataIssue] = []
    if not candles:
        return issues

    symbol = candles[0].symbol
    common = dict(symbol=symbol, timeframe=timeframe.value)

    ordered = sorted(candles, key=lambda c: c.open_time)
    if [c.open_time for c in candles] != [c.open_time for c in ordered]:
        issues.append(
            DataIssue(
                "ordering",
                IssueStatus.FAIL,
                "candles not sorted oldest -> newest",
                **common,
            )
        )
    else:
        issues.append(DataIssue("ordering", IssueStatus.PASS, "sorted", **common))

    open_times = [c.open_time for c in ordered]
    dupes = {t for t in open_times if open_times.count(t) > 1}
    if dupes:
        issues.append(
            DataIssue(
                "duplicates",
                IssueStatus.FAIL,
                f"duplicate open_times: {sorted(str(d) for d in dupes)[:5]}",
                **common,
            )
        )
    else:
        issues.append(DataIssue("duplicates", IssueStatus.PASS, "unique", **common))

    for candle in ordered:
        if candle.timeframe != timeframe:
            issues.append(
                DataIssue(
                    "timeframe_consistency",
                    IssueStatus.FAIL,
                    f"expected {timeframe.value}, got {candle.timeframe.value}",
                    symbol=candle.symbol,
                    timeframe=timeframe.value,
                    window_start=candle.open_time,
                )
            )
            break

    gaps = find_gaps(ordered)
    if gaps:
        preview = ", ".join(
            f"{s.isoformat()}..{e.isoformat()}" for s, e in gaps[:3]
        )
        issues.append(
            DataIssue(
                "gap_detection",
                IssueStatus.FAIL,
                f"{len(gaps)} gap(s): {preview}",
                window_start=gaps[0][0],
                window_end=gaps[-1][1],
                **common,
            )
        )
    else:
        issues.append(DataIssue("gap_detection", IssueStatus.PASS, "no gaps", **common))

    for candle in ordered:
        issues.extend(validate_candle(candle, now=now))

    return issues


def assert_valid(issues: Iterable[DataIssue]) -> None:
    """Raise DataValidationError if any issue FAILs (fail safely, §14.12)."""
    failed = [i for i in issues if i.status is IssueStatus.FAIL]
    if failed:
        raise DataValidationError(
            f"{len(failed)} data validation failure(s): {failed[0]}",
            issues=list(failed),
        )


def closed_only(candles: Iterable[Candle], now: datetime) -> list[Candle]:
    """Drop forming/future candles regardless of their is_closed flag.

    Defensive: never lets a live candle reach a closed-candle-only consumer,
    even if a venue mislabeled it (spec §14.4).
    """
    now = ensure_utc(now)
    return [c for c in candles if c.is_closed and c.close_time <= now]
