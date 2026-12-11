"""Curated explanation and major-event classifier behavior."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from aeigis.context.calendar import parse_events
from aeigis.context.explanations import classify_major, explain_event
from aeigis.risk.news import NewsEvent

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "context"
UTC = timezone.utc


def _events():
    payload = json.loads(
        (FIXTURES / "ff_calendar_thisweek.json").read_text(encoding="utf-8")
    )
    return parse_events(payload, currencies={"USD", "EUR", "GBP", "JPY"})


def _event(title: str, currency: str, **overrides) -> NewsEvent:
    values = {
        "title": title,
        "currency": currency,
        "scheduled_at": datetime(2026, 12, 10, 13, 30, tzinfo=UTC),
        "impact": "High",
        "forecast": "0.2%",
        "previous": "0.3%",
    }
    values.update(overrides)
    return NewsEvent(**values)


def test_classifier_tags_the_curated_majors_from_fixture() -> None:
    events = _events()
    by_title = {event.title: event for event in events}
    assert classify_major("Core CPI m/m", "USD") == "CORE_CPI"
    assert classify_major("CPI y/y", "USD") == "CPI"
    assert classify_major("FOMC Statement", "USD") == "FOMC"
    assert classify_major("Federal Funds Rate", "USD") == "FOMC"
    assert classify_major("GDP m/m", "GBP") == "GDP"
    assert classify_major("Unemployment Claims", "USD") == "UNEMPLOYMENT"
    assert by_title["Core CPI m/m"].currency == "USD"


def test_classifier_covers_nfp_pce_and_rate_decisions() -> None:
    assert classify_major("Non-Farm Employment Change", "USD") == "NFP"
    assert classify_major("Core PCE Price Index m/m", "USD") == "CORE_PCE"
    assert classify_major("PCE Price Index y/y", "USD") == "PCE"
    assert classify_major("Retail Sales m/m", "USD") == "RETAIL_SALES"
    assert classify_major("ECB Interest Rate Decision", "EUR") == "RATE_DECISION"
    assert classify_major("BOE Bank Rate", "GBP") == "RATE_DECISION"
    assert classify_major("BOJ Policy Rate", "JPY") == "RATE_DECISION"


def test_classifier_limits_majors_to_usd_eur_gbp_jpy() -> None:
    assert classify_major("RBA Rate Statement", "AUD") is None
    assert classify_major("Official Cash Rate", "NZD") is None
    assert classify_major("CPI m/m", "CAD") is None
    assert classify_major("FOMC Member Waller Speaks", "USD") is None


def test_known_explanation_includes_feed_values_and_playbook() -> None:
    event = _event("Core CPI m/m", "USD", forecast="0.2%", previous="0.3%")
    explanation = explain_event(event)
    assert explanation.is_major is True
    assert explanation.major_kind == "CORE_CPI"
    assert "0.2%" in explanation.how_to_read
    assert "0.3%" in explanation.how_to_read
    assert "hot" in explanation.how_to_read.lower()
    assert "cool" in explanation.how_to_read.lower()
    assert "underlying inflation" in explanation.what_it_measures.lower()
    assert "usually" in explanation.typical_reaction.lower()


def test_every_curated_kind_generates_an_explanation() -> None:
    cases = {
        "NFP": ("Non-Farm Employment Change", "USD"),
        "FOMC": ("FOMC Statement", "USD"),
        "CPI": ("CPI y/y", "USD"),
        "CORE_CPI": ("Core CPI y/y", "USD"),
        "GDP": ("GDP q/q", "USD"),
        "PCE": ("PCE Price Index m/m", "USD"),
        "CORE_PCE": ("Core PCE Price Index m/m", "USD"),
        "RETAIL_SALES": ("Retail Sales m/m", "USD"),
        "UNEMPLOYMENT": ("Unemployment Rate", "USD"),
        "RATE_DECISION": ("ECB Interest Rate Decision", "EUR"),
    }
    for kind, (title, currency) in cases.items():
        explanation = explain_event(_event(title, currency))
        assert explanation.major_kind == kind
        assert explanation.what_it_measures
        assert explanation.why_it_moves_currency
        assert explanation.typical_reaction


def test_rare_event_gets_neutral_one_liner_without_invented_values() -> None:
    event = _event(
        "ANZ Job Advertisements m/m",
        "USD",
        forecast="",
        previous="",
        impact="Low",
    )
    explanation = explain_event(event)
    assert explanation.is_major is False
    assert explanation.major_kind is None
    assert "no curated interpretation" in explanation.why_it_moves_currency
    assert "not published" in explanation.how_to_read
    assert "actual" in explanation.how_to_read.lower()
