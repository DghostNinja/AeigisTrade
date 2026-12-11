"""SQLite context store schema, upserts and read helpers."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from aeigis.context.calendar import parse_events
from aeigis.context.heatmap import build_heatmap, parse_markets
from aeigis.context.store import (
    ContextStore,
    load_news_events,
    read_latest_heatmap,
    read_news_events,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "context"
UTC = timezone.utc
CAPTURED = datetime(2026, 12, 11, 22, 0, tzinfo=UTC)


def _events():
    payload = json.loads(
        (FIXTURES / "ff_calendar_thisweek.json").read_text(encoding="utf-8")
    )
    return parse_events(payload, currencies={"USD", "EUR", "GBP", "JPY"})


def _heatmap():
    payload = json.loads(
        (FIXTURES / "coingecko_markets.json").read_text(encoding="utf-8")
    )
    coins = parse_markets(payload, top_n=25)
    return build_heatmap(
        coins, vs_currency="usd", captured_at=CAPTURED, top_n=25
    )


def test_news_upsert_is_idempotent_and_updates_fields(tmp_path) -> None:
    db = tmp_path / "context.db"
    events = _events()
    with ContextStore(str(db)) as store:
        assert store.upsert_news_events(events, fetched_at=CAPTURED) == len(events)
        first = store.counts()
        assert first["news_events"] == len(events)
        assert store.upsert_news_events(events, fetched_at=CAPTURED) == len(events)
        assert store.counts()["news_events"] == len(events)

        updated = events[0].model_copy(update={"forecast": "999%"})
        store.upsert_news_events([updated], fetched_at=CAPTURED)
        assert store.counts()["news_events"] == len(events)
        rows = store.get_news_events()
        match = next(row for row in rows if row["title"] == updated.title)
        assert match["forecast"] == "999%"


def test_news_rows_are_sorted_and_filterable(tmp_path) -> None:
    db = tmp_path / "context.db"
    events = _events()
    with ContextStore(str(db)) as store:
        store.upsert_news_events(events, fetched_at=CAPTURED)
        all_rows = store.get_news_events()
        assert [row["scheduled_at"] for row in all_rows] == sorted(
            row["scheduled_at"] for row in all_rows
        )
        usd = store.get_news_events({"USD"})
        assert usd
        assert all(row["currency"] == "USD" for row in usd)
        majors = [row for row in all_rows if row["is_major"]]
        assert majors
        assert all(row["major_kind"] for row in majors)


def test_heatmap_upsert_is_idempotent(tmp_path) -> None:
    db = tmp_path / "context.db"
    heatmap = _heatmap()
    with ContextStore(str(db)) as store:
        assert store.upsert_heatmap(heatmap, captured_at=CAPTURED) == 25
        first = store.counts()
        assert first == {
            "news_events": 0,
            "crypto_snapshots": 1,
            "crypto_coins": 25,
        }
        assert store.upsert_heatmap(heatmap, captured_at=CAPTURED) == 25
        assert store.counts() == first

        snapshot = store.latest_heatmap("usd")
        assert snapshot is not None
        assert snapshot["coins_count"] == 25
        assert snapshot["percent_up"] == heatmap.percent_up
        coins = store.get_coins(
            vs_currency="usd", captured_at=snapshot["captured_at"]
        )
        assert len(coins) == 25
        assert coins[0]["coin_id"] == "bitcoin"


def test_read_helpers_are_read_only_and_safe_on_missing_db(tmp_path) -> None:
    missing = tmp_path / "missing.db"
    assert read_news_events(missing) == []
    assert read_latest_heatmap(missing) == (None, [])
    assert load_news_events(missing) == []

    db = tmp_path / "context.db"
    events = _events()
    with ContextStore(str(db)) as store:
        store.upsert_news_events(events, fetched_at=CAPTURED)
        store.upsert_heatmap(_heatmap(), captured_at=CAPTURED)
    rows = read_news_events(db, {"EUR"})
    assert rows and all(row["currency"] == "EUR" for row in rows)
    snapshot, coins = read_latest_heatmap(db, "usd")
    assert snapshot is not None
    assert len(coins) == 25
    loaded = load_news_events(db, {"USD"})
    assert loaded and all(event.currency == "USD" for event in loaded)
