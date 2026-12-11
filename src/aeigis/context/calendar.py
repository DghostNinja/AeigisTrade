"""Forex Factory calendar fetch and parse via the faireconomy JSON mirror."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable, Optional, Sequence

import requests

from aeigis.contracts.timestamps import parse_iso_utc
from aeigis.risk.news import NewsEvent

THISWEEK_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
NEXTWEEK_URL = "https://nfs.faireconomy.media/ff_calendar_nextweek.json"
DEFAULT_SOURCES = (THISWEEK_URL, NEXTWEEK_URL)
SOURCE = "forexfactory-faireconomy"
USER_AGENT = "Aeigis/0.6 economic-calendar research"

VALID_IMPACTS = {"Low", "Medium", "High", "Holiday"}


class CalendarFetchError(RuntimeError):
    """The calendar source could not be fetched or parsed."""


@dataclass(frozen=True)
class CalendarFetchResult:
    events: tuple[NewsEvent, ...]
    sources_ok: tuple[str, ...] = field(default_factory=tuple)
    notes: tuple[str, ...] = field(default_factory=tuple)


def _impact(value: object) -> str:
    text = str(value or "").strip().title()
    return text if text in VALID_IMPACTS else "Low"


def _event_from_row(row: object) -> Optional[NewsEvent]:
    if not isinstance(row, dict):
        return None
    title = str(row.get("title") or "").strip()
    currency = str(row.get("country") or "").strip().upper()
    date_text = str(row.get("date") or "").strip()
    if not title or not currency or not date_text:
        return None
    try:
        scheduled_at = parse_iso_utc(date_text)
    except (TypeError, ValueError):
        try:
            scheduled_at = parse_iso_utc(
                datetime.fromisoformat(date_text).isoformat()
            )
        except (TypeError, ValueError):
            return None
    return NewsEvent(
        title=title,
        currency=currency,
        scheduled_at=scheduled_at,
        impact=_impact(row.get("impact")),
        forecast=str(row.get("forecast") or "").strip(),
        previous=str(row.get("previous") or "").strip(),
    )


def parse_events(
    payload: object,
    *,
    currencies: Optional[Iterable[str]] = None,
) -> list[NewsEvent]:
    """Parse a raw calendar list, normalizing dates to UTC and filtering codes."""
    if not isinstance(payload, list):
        raise CalendarFetchError("calendar payload is not a JSON list")
    wanted = {
        str(code).strip().upper()
        for code in (currencies or ())
        if str(code).strip()
    }
    events: dict[tuple[str, str, str], NewsEvent] = {}
    for row in payload:
        event = _event_from_row(row)
        if event is None:
            continue
        if wanted and event.currency not in wanted:
            continue
        key = (
            event.currency,
            event.title,
            event.scheduled_at.isoformat(),
        )
        existing = events.get(key)
        if existing is None or (
            not existing.forecast and event.forecast
        ) or (
            not existing.previous and event.previous
        ):
            events[key] = event
    return sorted(events.values(), key=lambda item: item.scheduled_at)


def merge_events(groups: Iterable[Iterable[NewsEvent]]) -> list[NewsEvent]:
    merged: dict[tuple[str, str, str], NewsEvent] = {}
    for group in groups:
        for event in group:
            key = (
                event.currency,
                event.title,
                event.scheduled_at.isoformat(),
            )
            existing = merged.get(key)
            if existing is None or (
                not existing.forecast and event.forecast
            ) or (
                not existing.previous and event.previous
            ):
                merged[key] = event
    return sorted(merged.values(), key=lambda item: item.scheduled_at)


def fetch_calendar(
    url: str,
    *,
    timeout: float = 15.0,
    session: Optional[requests.Session] = None,
) -> list[dict]:
    """Fetch one mirror URL and return the raw list. Raises on any failure."""
    client = session or requests
    response = client.get(
        url,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise CalendarFetchError(f"{url} did not return JSON") from exc
    if not isinstance(payload, list):
        raise CalendarFetchError(f"{url} did not return a JSON list")
    return payload


def fetch_calendar_sources(
    *,
    currencies: Optional[Iterable[str]] = None,
    timeout: float = 15.0,
    sources: Sequence[str] = DEFAULT_SOURCES,
    session: Optional[requests.Session] = None,
) -> CalendarFetchResult:
    """Fetch every source, keep what works and record what failed."""
    parsed: list[list[NewsEvent]] = []
    ok: list[str] = []
    notes: list[str] = []
    for url in sources:
        try:
            payload = fetch_calendar(url, timeout=timeout, session=session)
        except (requests.RequestException, CalendarFetchError) as exc:
            notes.append(f"{url}: {exc.__class__.__name__}: {exc}")
            continue
        ok.append(url)
        parsed.append(parse_events(payload, currencies=currencies))
    events = merge_events(parsed)
    if not ok:
        notes.append("no calendar source was reachable")
    return CalendarFetchResult(
        events=tuple(events),
        sources_ok=tuple(ok),
        notes=tuple(notes),
    )
