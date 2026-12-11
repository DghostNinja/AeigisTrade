"""Market-context layer: economic calendar, explanations and crypto breadth."""
from __future__ import annotations

from typing import Any

__all__ = [
    "CollectResult",
    "ContextStore",
    "EventExplanation",
    "Heatmap",
    "calendars",
    "classify_major",
    "collect_context",
    "explain_event",
    "fetch_calendar_sources",
    "fetch_heatmap",
    "news_risk",
    "risk_config_from_settings",
]


def __getattr__(name: str) -> Any:
    if name in {"calendar", "calendars"}:
        from aeigis.context import calendar as module

        return module
    if name == "CollectResult":
        from aeigis.context.service import CollectResult

        return CollectResult
    if name == "ContextStore":
        from aeigis.context.store import ContextStore

        return ContextStore
    if name == "EventExplanation":
        from aeigis.context.explanations import EventExplanation

        return EventExplanation
    if name == "Heatmap":
        from aeigis.context.heatmap import Heatmap

        return Heatmap
    if name == "classify_major":
        from aeigis.context.explanations import classify_major

        return classify_major
    if name == "collect_context":
        from aeigis.context.service import collect_context

        return collect_context
    if name == "explain_event":
        from aeigis.context.explanations import explain_event

        return explain_event
    if name == "fetch_calendar_sources":
        from aeigis.context.calendar import fetch_calendar_sources

        return fetch_calendar_sources
    if name == "fetch_heatmap":
        from aeigis.context.heatmap import fetch_heatmap

        return fetch_heatmap
    if name == "news_risk":
        from aeigis.risk.news import news_risk

        return news_risk
    if name == "risk_config_from_settings":
        from aeigis.context.config import risk_config_from_settings

        return risk_config_from_settings
    raise AttributeError(name)
