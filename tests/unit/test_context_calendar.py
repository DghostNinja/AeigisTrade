"""Calendar parsing, UTC normalization and graceful source failures."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from aeigis.context.calendar import (
    CalendarFetchError,
    merge_events,
    parse_events,
)
from aeigis.context import calendar as calendar_module

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "context"
UTC = timezone.utc


def _payload(name: str = "ff_calendar_thisweek.json"):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_parses_filters_and_normalizes_to_utc() -> None:
    events = parse_events(
        _payload(), currencies={"usd", "EUR", "GBP", "JPY"}
    )
    assert len(events) > 20
    assert all(event.currency in {"USD", "EUR", "GBP", "JPY"} for event in events)
    assert events == sorted(events, key=lambda event: event.scheduled_at)
    core = next(event for event in events if event.title == "Core CPI m/m")
    assert core.currency == "USD"
    assert core.impact == "High"
    assert core.scheduled_at == datetime(2026, 12, 10, 13, 30, tzinfo=UTC)
    assert core.forecast == "0.2%"
    assert core.previous == "0.3%"


def test_parsing_skips_malformed_rows_and_unknown_currencies() -> None:
    payload = [
        {"title": "Good", "country": "USD", "date": "2026-12-10T08:30:00-05:00", "impact": "High"},
        {"title": "", "country": "USD", "date": "2026-12-10T08:30:00-05:00"},
        {"title": "Bad date", "country": "EUR", "date": "not-a-date"},
        {"title": "AUD event", "country": "AUD", "date": "2026-12-10T08:30:00-05:00"},
        "not a row",
    ]
    events = parse_events(payload, currencies={"USD", "EUR"})
    assert [event.title for event in events] == ["Good"]


def test_non_list_payload_is_rejected() -> None:
    with pytest.raises(CalendarFetchError):
        parse_events({"title": "x"})


def test_merge_events_deduplicates_by_currency_title_and_time() -> None:
    first = parse_events(
        [
            {
                "title": "CPI m/m",
                "country": "USD",
                "date": "2026-12-10T08:30:00-05:00",
                "impact": "High",
                "forecast": "",
                "previous": "0.2%",
            }
        ]
    )
    second = parse_events(
        [
            {
                "title": "CPI m/m",
                "country": "USD",
                "date": "2026-12-10T08:30:00-05:00",
                "impact": "High",
                "forecast": "0.3%",
                "previous": "0.2%",
            }
        ]
    )
    merged = merge_events([first, second])
    assert len(merged) == 1
    assert merged[0].forecast == "0.3%"


def test_fetch_sources_keeps_working_source_and_notes_failure(monkeypatch) -> None:
    payload = _payload()

    def fake_fetch(url, *, timeout=15.0, session=None):
        if "thisweek" in url:
            return payload
        raise CalendarFetchError("404")

    monkeypatch.setattr(calendar_module, "fetch_calendar", fake_fetch)
    result = calendar_module.fetch_calendar_sources(
        currencies={"USD", "EUR", "GBP", "JPY"}
    )
    assert result.events
    assert len(result.sources_ok) == 1
    assert any("404" in note for note in result.notes)

    monkeypatch.setattr(
        calendar_module,
        "fetch_calendar",
        lambda *args, **kwargs: (_ for _ in ()).throw(CalendarFetchError("down")),
    )
    failed = calendar_module.fetch_calendar_sources()
    assert failed.events == ()
    assert failed.sources_ok == ()
    assert any("no calendar source" in note for note in failed.notes)
