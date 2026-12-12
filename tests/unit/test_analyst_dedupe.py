"""Analyst de-duplication suppresses repeat alerts and persists across restarts."""
from __future__ import annotations

from datetime import timedelta

from aeigis.analyst.dedupe import DedupeStore, setup_key
from tests.unit.analyst_fixtures import require_plan


def test_dedupe_suppresses_repeats(tmp_path) -> None:
    plan = require_plan()
    key = setup_key(plan.symbol, plan.setup_timeframe.value, plan.setup_id)
    store = DedupeStore(tmp_path / "dedupe.json")

    assert store.should_alert(
        key, now=plan.as_of, valid_until=plan.as_of + timedelta(hours=1)
    )
    store.mark_sent(
        key, now=plan.as_of, valid_until=plan.as_of + timedelta(hours=1)
    )
    assert not store.should_alert(
        key, now=plan.as_of, valid_until=plan.as_of + timedelta(hours=1)
    )

    # A new process reading the same file still suppresses the key.
    reloaded = DedupeStore(tmp_path / "dedupe.json")
    assert not reloaded.should_alert(
        key, now=plan.as_of, valid_until=plan.as_of + timedelta(hours=1)
    )


def test_different_setup_key_alerts(tmp_path) -> None:
    store = DedupeStore(tmp_path / "dedupe.json")
    from datetime import datetime, timezone

    now = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    first = setup_key("frxEURUSD", "M15", "SETUP:A")
    second = setup_key("frxEURUSD", "M15", "SETUP:B")
    store.mark_sent(first, now=now, valid_until=now + timedelta(hours=1))
    assert not store.should_alert(
        first, now=now, valid_until=now + timedelta(hours=1)
    )
    assert store.should_alert(
        second, now=now, valid_until=now + timedelta(hours=1)
    )


def test_expired_key_can_alert_after_cooldown(tmp_path) -> None:
    from datetime import datetime, timezone

    store = DedupeStore(tmp_path / "dedupe.json")
    now = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    key = setup_key("frxEURUSD", "M15", "SETUP:OLD")
    store.mark_sent(key, now=now, valid_until=now + timedelta(minutes=1))
    soon = now + timedelta(minutes=2)
    assert not store.should_alert(
        key,
        now=soon,
        valid_until=now + timedelta(hours=1),
        cooldown_seconds=600,
    )
    later = now + timedelta(hours=1)
    assert store.should_alert(key, now=later, valid_until=later + timedelta(hours=1))


def test_prune_drops_old_records(tmp_path) -> None:
    from datetime import datetime, timezone

    store = DedupeStore(tmp_path / "dedupe.json")
    now = datetime(2026, 6, 1, 12, tzinfo=timezone.utc)
    key = setup_key("frxEURUSD", "M15", "SETUP:OLD")
    store.mark_sent(key, now=now, valid_until=now + timedelta(hours=1))
    assert store.prune(before=now + timedelta(days=1)) == 1
    assert store.get(key) is None
