"""Analyst message formatting: rich mobile HTML, levels, checklist, no dashes."""
from __future__ import annotations

import dataclasses
import re
from html.parser import HTMLParser

from aeigis.analyst.format import (
    DASH_CHARS,
    MAX_MESSAGE_LENGTH,
    format_plan_message,
)
from tests.unit.analyst_fixtures import require_plan


class _TagCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[str] = []
        self.tags: list[str] = []
        self.balanced = True

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag not in {"br"}:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        self.tags.append(f"/{tag}")
        if not self.stack or self.stack[-1] != tag:
            self.balanced = False
            return
        self.stack.pop()


def _assert_valid_telegram_html(message: str) -> None:
    collector = _TagCollector()
    collector.feed(message)
    collector.close()
    assert collector.balanced, collector.stack
    assert collector.stack == []
    assert set(collector.tags) <= {
        "b",
        "code",
        "pre",
        "a",
        "/b",
        "/code",
        "/pre",
        "/a",
    }


def test_message_has_headline_levels_context_and_link() -> None:
    plan = require_plan()
    message = format_plan_message(plan)

    assert f"<b>{plan.display_name} {plan.side_label}</b>" in message
    assert f"<b>Entry</b> <code>{plan.entry.normalize():f}</code>" in message
    assert "<b>Levels</b>" in message
    assert "<pre>" in message and "</pre>" in message
    assert "Entry" in message
    assert "Stop" in message
    assert "Target" in message
    assert "Size" in message
    assert "100.00 (1.0% of 10,000.00)" in message
    assert "<b>R:R</b> <code>1:2.5</code>" in message
    assert "<b>Context</b>" in message
    assert "<b>Bias</b> BULLISH" in message
    assert "<b>Trend</b> BULLISH" in message
    assert "<b>Session</b>" in message
    assert "<b>Setup</b> M15 BOS order block retest" in message
    assert "<b>Valid until</b>" in message
    assert "<b>Why</b>" in message
    assert "<b>Invalidation</b>" in message
    assert "<b>News</b>" in message
    assert "<b>Pre-trade checklist</b>" in message
    assert "Price is still at or near the entry" in message
    assert "http://127.0.0.1:8787/" in message
    assert "tf=M15" in message
    assert "not an execution confirmation" in message
    assert len(message) <= MAX_MESSAGE_LENGTH
    _assert_valid_telegram_html(message)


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
        why="Bias \u2013 retest <now> & hold",
    )
    message = format_plan_message(dirty)
    assert "&lt;desk&gt;" in message
    assert "&lt;soon&gt;" in message
    assert "&lt;now&gt;" in message
    assert "&amp;" in message
    for dash in DASH_CHARS:
        assert dash not in message
    _assert_valid_telegram_html(message)


def test_checklist_has_four_short_numbered_items() -> None:
    message = format_plan_message(require_plan())
    checklist = [
        line for line in message.splitlines() if re.match(r"^\d+\. ", line)
    ]
    assert len(checklist) == 4
    assert all(len(line) < 70 for line in checklist)
