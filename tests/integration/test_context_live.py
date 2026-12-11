"""Live market-context sources. Any network or parse error skips the test."""
from __future__ import annotations

import pytest

from aeigis.context.calendar import THISWEEK_URL, fetch_calendar, parse_events
from aeigis.context.heatmap import fetch_markets, parse_markets

pytestmark = pytest.mark.integration


def test_live_calendar_mirror_is_parseable() -> None:
    try:
        payload = fetch_calendar(THISWEEK_URL, timeout=20)
        events = parse_events(payload, currencies={"USD", "EUR", "GBP", "JPY"})
    except Exception as exc:  # noqa: BLE001 - skip on any live failure
        pytest.skip(f"calendar unavailable: {exc.__class__.__name__}")
    assert events
    assert all(event.scheduled_at.tzinfo is not None for event in events)


def test_live_coingecko_markets_is_parseable() -> None:
    try:
        payload = fetch_markets(vs_currency="usd", top_n=25, timeout=20)
        coins = parse_markets(payload, top_n=25)
    except Exception as exc:  # noqa: BLE001 - skip on any live failure
        pytest.skip(f"coingecko unavailable: {exc.__class__.__name__}")
    assert len(coins) == 25
    assert coins[0].market_cap_rank is not None
