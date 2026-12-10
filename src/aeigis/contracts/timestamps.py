"""Shared UTC datetime helpers for contracts."""
from __future__ import annotations

from datetime import datetime, timezone

UTC = timezone.utc


def ensure_utc(value: datetime) -> datetime:
    """Return an equivalent timezone-aware UTC datetime.

    Naive datetimes are rejected: silently assuming a local zone is how
    lookahead/alignment bugs start (ARCHITECTURE §4, spec §12).
    """
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"datetime must be timezone-aware UTC, got naive: {value!r}")
    return value.astimezone(UTC)


def parse_iso_utc(value: str) -> datetime:
    """Parse an ISO-8601 timestamp (with or without 'Z') into aware UTC.

    Handles venues that emit more than 6 fractional digits (OANDA emits
    nanoseconds) by truncating to microseconds.
    """
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    if "." in text:
        head, _, tail = text.partition(".")
        frac = ""
        offset = ""
        for i, ch in enumerate(tail):
            if ch.isdigit():
                frac += ch
            else:
                offset = tail[i:]
                break
        else:
            offset = ""
        text = f"{head}.{frac[:6].ljust(6, '0')}{offset}"
    dt = datetime.fromisoformat(text)
    return ensure_utc(dt)


def now_utc() -> datetime:
    return datetime.now(UTC)
