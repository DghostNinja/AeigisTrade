"""Analyst message formatting: mobile HTML, levels, checklist, no dashes."""
from __future__ import annotations

import dataclasses

from aeigis.analyst.format import DASH_CHARS, format_plan_message
from tests.unit.analyst_fixtures import require_plan


def test_message_contains_levels_checklist_and_dashboard_link() -> None:
    plan = require_plan()
    message = format_plan_message(plan)

    assert plan.display_name in message
    assert plan.direction_label in message
    assert f"<b>Entry:</b> <code>{plan.entry.normalize():f}</code>" in message
    assert "<b>Stop:</b>" in message
    assert "<b>Target:</b>" in message
    assert "<b>Size:</b>" in message
    assert "<b>Risk:</b> 100.00 (1.0% of 10,000.00)" in message
    assert "<b>R:R:</b> 1:2.5" in message
    assert "<b>H4 bias:</b> BULLISH" in message
    assert "Pre-trade checklist" in message
    assert "Price is still at or near the entry" in message
    assert "http://127.0.0.1:8787/" in message
    assert "tf=M15" in message
    assert "not an execution confirmation" in message


def test_message_has_zero_em_or_en_dashes() -> None:
    plan = require_plan()
    message = format_plan_message(plan)
    for dash in DASH_CHARS:
        assert dash not in message


def test_dynamic_text_is_html_escaped_and_dash_cleaned() -> None:
    plan = require_plan()
    dirty = dataclasses.replace(
        plan,
        display_name="A&B <desk>",
        news_note="NFP \u2013 CPI \u2014 FOMC <soon> & later",
    )
    message = format_plan_message(dirty)
    assert "&lt;desk&gt;" in message
    assert "&lt;soon&gt;" in message
    assert "&amp;" in message
    for dash in DASH_CHARS:
        assert dash not in message


def test_checklist_has_four_short_items() -> None:
    message = format_plan_message(require_plan())
    checklist = [
        line for line in message.splitlines() if line.startswith("- ")
    ]
    assert len(checklist) == 4
    assert all(len(line) < 60 for line in checklist)
