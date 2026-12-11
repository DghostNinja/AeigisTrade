"""Collect market context and shape it for the dashboard."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

import requests

from aeigis.config.settings import Settings, load_settings
from aeigis.context.calendar import (
    CalendarFetchResult,
    fetch_calendar_sources,
)
from aeigis.context.explanations import classify_major, explain_event
from aeigis.context.heatmap import (
    Heatmap,
    HeatmapFetchError,
    build_heatmap,
    fetch_markets,
    parse_markets,
)
from aeigis.context.store import (
    ContextStore,
    load_news_events,
    read_latest_heatmap,
    read_news_events,
)
from aeigis.contracts.timestamps import ensure_utc, now_utc
from aeigis.risk.news import NewsEvent


@dataclass(frozen=True)
class CollectResult:
    db_path: str
    captured_at: datetime
    news_fetched: int
    news_stored: int
    coins_fetched: int
    coins_stored: int
    sources_ok: tuple[str, ...] = field(default_factory=tuple)
    notes: tuple[str, ...] = field(default_factory=tuple)
    news_total: int = 0
    snapshot_total: int = 0
    coin_total: int = 0

    def as_dict(self) -> dict[str, object]:
        return {
            "db_path": self.db_path,
            "captured_at": self.captured_at.isoformat(),
            "news_fetched": self.news_fetched,
            "news_stored": self.news_stored,
            "coins_fetched": self.coins_fetched,
            "coins_stored": self.coins_stored,
            "sources_ok": list(self.sources_ok),
            "notes": list(self.notes),
            "news_total": self.news_total,
            "snapshot_total": self.snapshot_total,
            "coin_total": self.coin_total,
        }


def collect_context(
    db_path: str,
    *,
    settings: Optional[Settings] = None,
    now: Optional[datetime] = None,
    timeout: Optional[float] = None,
) -> CollectResult:
    """Fetch the live calendar and crypto snapshot, then upsert both."""
    cfg = settings or load_settings()
    moment = ensure_utc(now or now_utc())
    http_timeout = timeout if timeout is not None else cfg.http_timeout_seconds
    notes: list[str] = []
    sources_ok: list[str] = []
    news_fetched = 0
    news_stored = 0
    coins_fetched = 0
    coins_stored = 0

    calendar: CalendarFetchResult = fetch_calendar_sources(
        currencies=cfg.news_currencies,
        timeout=http_timeout,
    )
    sources_ok.extend(calendar.sources_ok)
    notes.extend(calendar.notes)
    news_fetched = len(calendar.events)

    heatmap: Optional[Heatmap] = None
    try:
        payload = fetch_markets(
            vs_currency=cfg.coingecko_vs,
            top_n=cfg.heatmap_top_n,
            timeout=http_timeout,
        )
        coins = parse_markets(payload, top_n=cfg.heatmap_top_n)
        coins_fetched = len(coins)
        if coins:
            heatmap = build_heatmap(
                coins,
                vs_currency=cfg.coingecko_vs,
                captured_at=moment,
                top_n=cfg.heatmap_top_n,
            )
            sources_ok.append("coingecko")
        else:
            notes.append("coingecko returned no usable coin rows")
    except (requests.RequestException, HeatmapFetchError) as exc:
        notes.append(f"coingecko: {exc.__class__.__name__}")

    with ContextStore(db_path) as store:
        if calendar.events:
            news_stored = store.upsert_news_events(
                calendar.events, fetched_at=moment
            )
        if heatmap is not None:
            coins_stored = store.upsert_heatmap(heatmap, captured_at=moment)
        counts = store.counts()

    if not calendar.events:
        notes.append("calendar produced no events; risk filter would fail open")
    if heatmap is None:
        notes.append("heatmap was not stored because no coin data was available")

    return CollectResult(
        db_path=db_path,
        captured_at=moment,
        news_fetched=news_fetched,
        news_stored=news_stored,
        coins_fetched=coins_fetched,
        coins_stored=coins_stored,
        sources_ok=tuple(sources_ok),
        notes=tuple(notes),
        news_total=counts["news_events"],
        snapshot_total=counts["crypto_snapshots"],
        coin_total=counts["crypto_coins"],
    )


def _week_bounds(moment: datetime) -> tuple[datetime, datetime]:
    start = moment - timedelta(
        days=moment.weekday(),
        hours=moment.hour,
        minutes=moment.minute,
        seconds=moment.second,
        microseconds=moment.microsecond,
    )
    return start, start + timedelta(days=7)


def _event_payload(
    title: str,
    currency: str,
    scheduled_at: str,
    impact: str,
    forecast: str,
    previous: str,
) -> dict[str, object]:
    event = NewsEvent(
        title=title,
        currency=currency,
        scheduled_at=datetime.fromisoformat(scheduled_at),
        impact=impact,
        forecast=forecast,
        previous=previous,
    )
    kind = classify_major(event.title, event.currency)
    explanation = explain_event(event).as_dict()
    return {
        "title": event.title,
        "currency": event.currency,
        "scheduled_at": event.scheduled_at.isoformat(),
        "impact": event.impact,
        "forecast": event.forecast,
        "previous": event.previous,
        "is_major": kind is not None,
        "major_kind": kind,
        "explanation": explanation,
    }


def _empty_context(note: str) -> dict[str, object]:
    return {
        "news": [],
        "major_events": [],
        "next_major": None,
        "heatmap": None,
        "notes": [note],
        "sources": {},
    }


def build_dashboard_context(
    db_path: str | Path,
    *,
    currencies: Optional[Iterable[str]] = None,
    vs_currency: str = "usd",
    now: Optional[datetime] = None,
) -> dict[str, object]:
    """Build the JSON-safe context block used by the dashboard panels."""
    moment = ensure_utc(now or now_utc())
    location = Path(db_path).expanduser()
    if not location.exists():
        return _empty_context(
            "No market-context database yet. Run python -m aeigis.context collect."
        )
    rows = read_news_events(location, currencies)
    snapshot, coin_rows = read_latest_heatmap(location, vs_currency)
    if not rows and snapshot is None:
        return _empty_context(
            "No cached calendar or heatmap rows yet. Run "
            "python -m aeigis.context collect."
        )

    events: list[dict[str, object]] = []
    for row in rows:
        try:
            events.append(
                _event_payload(
                    str(row.get("title") or ""),
                    str(row.get("currency") or ""),
                    str(row.get("scheduled_at") or ""),
                    str(row.get("impact") or "Low"),
                    str(row.get("forecast") or ""),
                    str(row.get("previous") or ""),
                )
            )
        except (TypeError, ValueError):
            continue

    week_start, week_end = _week_bounds(moment)
    major_events = [
        event
        for event in events
        if event["is_major"]
        and week_start
        <= datetime.fromisoformat(str(event["scheduled_at"]))
        < week_end
    ]
    upcoming = [
        event
        for event in events
        if event["is_major"]
        and datetime.fromisoformat(str(event["scheduled_at"])) >= moment
    ]
    next_major = min(
        upcoming,
        key=lambda event: str(event["scheduled_at"]),
    ) if upcoming else None

    heatmap = None
    if snapshot is not None:
        heatmap = {
            "captured_at": snapshot.get("captured_at"),
            "vs_currency": snapshot.get("vs_currency"),
            "top_n": snapshot.get("top_n"),
            "coins_count": snapshot.get("coins_count"),
            "percent_up": snapshot.get("percent_up"),
            "median_change_24h": snapshot.get("median_change_24h"),
            "total_market_cap": snapshot.get("total_market_cap"),
            "breadth_read": snapshot.get("breadth_read"),
            "coins": [
                {
                    "id": coin.get("coin_id"),
                    "symbol": coin.get("symbol"),
                    "name": coin.get("name"),
                    "market_cap_rank": coin.get("market_cap_rank"),
                    "current_price": coin.get("current_price"),
                    "market_cap": coin.get("market_cap"),
                    "change_24h": coin.get("change_24h"),
                }
                for coin in coin_rows
            ],
        }

    notes: list[str] = []
    if not rows:
        notes.append("No cached calendar events are available.")
    if snapshot is None:
        notes.append("No cached crypto heatmap is available.")

    return {
        "news": events,
        "major_events": major_events,
        "next_major": next_major,
        "heatmap": heatmap,
        "notes": notes,
        "sources": {
            "calendar": "Forex Factory via faireconomy JSON mirror",
            "heatmap": "CoinGecko markets API",
        },
        "generated_at": moment.isoformat(),
    }


def news_events_for_risk(
    db_path: str | Path,
    *,
    currencies: Optional[Iterable[str]] = None,
) -> list[NewsEvent]:
    """Convenience bridge for callers that feed the risk engine."""
    return load_news_events(db_path, currencies)
