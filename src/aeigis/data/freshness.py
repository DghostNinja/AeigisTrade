"""Freshness checks: staleness vs now, gap awareness, forming-candle rules.

The forming candle is NEVER counted as closed data. A series is stale when
its newest CLOSED candle's close time is older than the allowed age
(default: N timeframe periods), when no closed candle exists at all, or when
the recent window contains gaps.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Optional, Sequence

from aeigis.contracts.enums import Timeframe
from aeigis.contracts.market import Candle
from aeigis.contracts.timestamps import ensure_utc
from aeigis.data.validation import find_gaps


@dataclass(frozen=True)
class FreshnessReport:
    symbol: str
    timeframe: Timeframe
    as_of: datetime
    last_closed_open_time: Optional[datetime]
    last_closed_close_time: Optional[datetime]
    age_seconds: Optional[float]
    max_age_seconds: float
    is_stale: bool
    has_gaps: bool
    forming_present: bool
    status: str  # FRESH | STALE | NO_DATA
    reasons: tuple[str, ...]

    @property
    def is_fresh(self) -> bool:
        return self.status == "FRESH"


def check_freshness(
    candles: Sequence[Candle],
    timeframe: Timeframe,
    *,
    now: datetime,
    max_age_periods: int = 3,
) -> FreshnessReport:
    """Evaluate whether candle data is fresh enough to trade on.

    Rules:
    - only candles whose window has fully elapsed count as closed;
    - a candle marked closed but whose window has not elapsed is treated as
      forming (defensive, venue mislabel);
    - stale when now > last_closed_close_time + max_age_periods * timeframe;
    - NO_DATA when no closed candle exists;
    - gaps anywhere in the series set has_gaps (WARN, combined with staleness).
    """
    if max_age_periods < 1:
        raise ValueError("max_age_periods must be >= 1")
    now = ensure_utc(now)
    max_age_seconds = timeframe.seconds * max_age_periods

    tf_rows = [c for c in candles if c.timeframe == timeframe]
    # Candles a venue claims are closed but whose window has not elapsed:
    # clock skew or venue mislabel: must never count as usable closed data.
    skewed = [c for c in tf_rows if c.is_closed and c.close_time > now]
    closed = [c for c in tf_rows if c.is_closed and c.close_time <= now]
    forming = [c for c in tf_rows if c.is_forming_at(now)]
    gaps = find_gaps(sorted(closed, key=lambda c: c.open_time)) if len(closed) > 1 else []
    has_gaps = bool(gaps)

    reasons: list[str] = []
    if skewed:
        reasons.append(
            f"{len(skewed)} candle(s) marked closed but closing in the future "
            f"({skewed[0].close_time.isoformat()}): clock skew or venue mislabel"
        )

    if not closed:
        reasons.append("no closed candles available")
        return FreshnessReport(
            symbol=candles[0].symbol if candles else "",
            timeframe=timeframe,
            as_of=now,
            last_closed_open_time=None,
            last_closed_close_time=None,
            age_seconds=None,
            max_age_seconds=max_age_seconds,
            is_stale=True,
            has_gaps=has_gaps,
            forming_present=bool(forming),
            status="NO_DATA",
            reasons=tuple(reasons),
        )

    last_closed = max(closed, key=lambda c: c.open_time)
    last_close_time = last_closed.close_time
    age_seconds = (now - last_close_time).total_seconds()

    is_stale = False
    if age_seconds > max_age_seconds:
        reasons.append(
            f"last closed candle is {age_seconds:.0f}s old (max {max_age_seconds:.0f}s)"
        )
        is_stale = True
    if has_gaps:
        reasons.append(f"{len(gaps)} gap(s) in closed candle series (data incomplete)")
    if skewed:
        is_stale = True

    # Gaps alone do not flip freshness (a fresh head with an old hole is still
    # tradeable for the latest structure); staleness is driven by age/skew.
    status = "STALE" if is_stale else "FRESH"

    return FreshnessReport(
        symbol=last_closed.symbol,
        timeframe=timeframe,
        as_of=now,
        last_closed_open_time=last_closed.open_time,
        last_closed_close_time=last_close_time,
        age_seconds=age_seconds,
        max_age_seconds=max_age_seconds,
        is_stale=is_stale,
        has_gaps=has_gaps,
        forming_present=bool(forming),
        status=status,
        reasons=tuple(reasons),
    )


def candle_fresh(
    last_closed_close_time: Optional[datetime],
    timeframe_seconds: int,
    now: datetime,
    tolerance: float = 2.0,
) -> tuple[bool, str]:
    """Check whether the newest closed candle is recent enough to trade on.

    A series is fresh when the age of its newest closed candle is at most
    ``tolerance`` times the bar duration. ``tolerance=2.0`` means the last
    closed bar may be up to two bars old, which covers normal close latency
    plus one missed fetch without accepting an old head. Missing, future and
    over-age close times are all reported as stale.
    """
    if timeframe_seconds <= 0:
        raise ValueError("timeframe_seconds must be > 0")
    if tolerance < 0:
        raise ValueError("tolerance must be >= 0")
    moment = ensure_utc(now)
    if last_closed_close_time is None:
        return False, "no closed candle available"

    last_close = ensure_utc(last_closed_close_time)
    age_seconds = (moment - last_close).total_seconds()
    max_age_seconds = float(tolerance) * int(timeframe_seconds)

    if age_seconds < 0:
        return (
            False,
            f"newest closed candle closes {-age_seconds:.0f}s in the future",
        )
    if age_seconds > max_age_seconds:
        return (
            False,
            f"age {age_seconds:.0f}s exceeds {max_age_seconds:.0f}s "
            f"({tolerance:g} x {int(timeframe_seconds)}s bar)",
        )
    return (
        True,
        f"age {age_seconds:.0f}s within {max_age_seconds:.0f}s",
    )


class StaleDataError(RuntimeError):
    """Market data is stale/incomplete; callers must fail safely (§14.12)."""


def assert_fresh(report: FreshnessReport) -> None:
    """Raise if data must not be traded on (risk engine calls this later)."""
    if not report.is_fresh:
        raise StaleDataError(f"market data not fresh: {'; '.join(report.reasons)}")
