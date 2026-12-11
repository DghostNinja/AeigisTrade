"""Deterministic economic-calendar filter for the risk engine.

The risk package keeps its pure-input contract: the caller supplies the
calendar events and the engine computes the window test without a clock,
network, database or LLM. An empty event set is treated as missing data and
fails open so an unreachable calendar never blocks every trade.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Iterable, Optional

from pydantic import BaseModel, ConfigDict, field_validator

from aeigis.contracts.timestamps import ensure_utc

IMPACT_ORDER = {"Low": 1, "Medium": 2, "High": 3}
IMPACTS = tuple(IMPACT_ORDER)


def normalize_impact(value: object) -> str:
    text = str(value or "").strip().title()
    return text if text in IMPACTS else "Low"


def impact_rank(value: object) -> int:
    return IMPACT_ORDER.get(normalize_impact(value), 0)


class NewsEvent(BaseModel):
    """One economic-calendar row in UTC."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    title: str
    currency: str
    scheduled_at: datetime
    impact: str = "Low"
    forecast: str = ""
    previous: str = ""

    @field_validator("title")
    @classmethod
    def _title_not_empty(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("title must not be empty")
        return text

    @field_validator("currency")
    @classmethod
    def _currency(cls, value: str) -> str:
        text = str(value).strip().upper()
        if not text:
            raise ValueError("currency must not be empty")
        return text

    @field_validator("impact")
    @classmethod
    def _impact(cls, value: object) -> str:
        return normalize_impact(value)

    @field_validator("scheduled_at")
    @classmethod
    def _scheduled_at(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @field_validator("forecast", "previous")
    @classmethod
    def _text(cls, value: object) -> str:
        return "" if value is None else str(value).strip()


@dataclass(frozen=True)
class NewsRiskResult:
    blocked: bool
    detail: str
    window_minutes: int
    min_impact: str
    data_available: bool
    conflicts: tuple[NewsEvent, ...] = field(default_factory=tuple)


def instrument_currencies(symbol: str) -> tuple[str, ...]:
    """Extract the currency codes from a pair such as ``EUR/USD``."""
    text = str(symbol or "").strip().upper()
    if not text:
        return ()
    if "/" in text:
        parts = text.split("/")
        base = parts[0].strip()
        quote = parts[1].split(":")[0].strip() if len(parts) > 1 else ""
        return tuple(code for code in (base, quote) if code)
    if ":" in text:
        text = text.split(":")[0]
    if len(text) == 6 and text.isalpha():
        return (text[:3], text[3:])
    return (text,) if text.isalpha() else ()


def news_risk(
    events: Optional[Iterable[NewsEvent]],
    instrument_currencies: Iterable[str],
    timestamp: datetime,
    *,
    window_minutes: int = 30,
    min_impact: str = "High",
) -> NewsRiskResult:
    """Return a blocking result when a matching event sits inside the window.

    The window is inclusive on both sides: an event exactly ``window_minutes``
    before or after ``timestamp`` blocks the trade. Missing event data returns
    ``blocked=False`` with ``data_available=False`` so the caller can record the
    fail-open condition honestly.
    """
    moment = ensure_utc(timestamp)
    minimum = normalize_impact(min_impact)
    if str(min_impact or "").strip().title() not in IMPACTS:
        raise ValueError(f"min_impact must be one of {IMPACTS}, got {min_impact!r}")
    window = timedelta(minutes=max(0, int(window_minutes)))
    event_list = tuple(events or ())
    currencies = {
        str(currency).strip().upper()
        for currency in instrument_currencies
        if str(currency).strip()
    }
    window_text = f"+/-{window_minutes} minutes"

    if not event_list:
        return NewsRiskResult(
            blocked=False,
            detail=(
                "news filter enabled but no calendar events are available; "
                f"failing open on data absence ({window_text}, min impact {minimum})"
            ),
            window_minutes=window_minutes,
            min_impact=minimum,
            data_available=False,
        )

    conflicts = []
    for event in event_list:
        if event.currency.upper() not in currencies:
            continue
        if impact_rank(event.impact) < IMPACT_ORDER[minimum]:
            continue
        if abs(moment - ensure_utc(event.scheduled_at)) <= window:
            conflicts.append(event)

    if conflicts:
        conflicts.sort(key=lambda item: abs(moment - item.scheduled_at))
        first = conflicts[0]
        detail = (
            f"{normalize_impact(first.impact)}-impact {first.currency} event "
            f"{first.title!r} at {first.scheduled_at.isoformat()} is inside "
            f"{window_text} of {moment.isoformat()}"
        )
        return NewsRiskResult(
            blocked=True,
            detail=detail,
            window_minutes=window_minutes,
            min_impact=minimum,
            data_available=True,
            conflicts=tuple(conflicts),
        )

    codes = ", ".join(sorted(currencies)) or "none"
    return NewsRiskResult(
        blocked=False,
        detail=(
            f"no {minimum}-impact event within {window_text} for {codes}"
        ),
        window_minutes=window_minutes,
        min_impact=minimum,
        data_available=True,
    )
