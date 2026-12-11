"""Dashboard panels render cached calendar and heatmap fixture data."""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from aeigis.context.calendar import parse_events
from aeigis.context.heatmap import build_heatmap, parse_markets
from aeigis.context.store import ContextStore
from aeigis.dashboard import generate_dashboard, load_dashboard_data, render_dashboard
from aeigis.forward.store import ForwardLog

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "context"
UTC = timezone.utc
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
CAPTURED = datetime(2026, 12, 11, 22, 0, tzinfo=UTC)
DASH_CHARS = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")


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


def _make_db(tmp_path: Path, *, with_context: bool) -> Path:
    db = tmp_path / "journal.db"
    ForwardLog(str(db)).close()
    if with_context:
        with ContextStore(str(db)) as store:
            store.upsert_news_events(_events(), fetched_at=CAPTURED)
            store.upsert_heatmap(_heatmap(), captured_at=CAPTURED)
    return db


def _load(db: Path):
    return load_dashboard_data(
        db,
        reports_dir=None,
        context_db=db,
        news_currencies={"USD", "EUR", "GBP", "JPY"},
        heatmap_vs="usd",
        now=NOW,
    )


def test_context_payload_contains_calendar_and_heatmap(tmp_path) -> None:
    data = _load(_make_db(tmp_path, with_context=True))
    context = data["context"]
    assert len(context["news"]) == 74
    assert context["major_events"]
    assert context["next_major"] is not None
    assert context["next_major"]["scheduled_at"] >= NOW.isoformat()
    core = next(
        event for event in context["news"] if event["title"] == "Core CPI m/m"
    )
    assert core["is_major"] is True
    assert core["major_kind"] == "CORE_CPI"
    assert core["forecast"] == "0.2%"
    assert core["previous"] == "0.3%"
    explanation = core["explanation"]
    assert explanation["what_it_measures"]
    assert explanation["why_it_moves_currency"]
    assert "0.2%" in explanation["how_to_read"]
    assert explanation["typical_reaction"]

    heatmap = context["heatmap"]
    assert heatmap is not None
    assert len(heatmap["coins"]) == 25
    assert heatmap["breadth_read"]
    assert heatmap["percent_up"] is not None
    assert heatmap["median_change_24h"] is not None
    assert heatmap["total_market_cap"] is not None


def test_context_payload_is_honest_when_tables_are_missing(tmp_path) -> None:
    data = _load(_make_db(tmp_path, with_context=False))
    context = data["context"]
    assert context["news"] == []
    assert context["heatmap"] is None
    assert context["notes"]


def test_dashboard_renders_the_new_panels_without_dashes(tmp_path) -> None:
    data = _load(_make_db(tmp_path, with_context=True))
    html = render_dashboard(data)
    for marker in (
        'id="majorEventsBanner"',
        'id="calendarList"',
        'id="heatmapPanel"',
        "Major events this week",
        "Economic calendar",
        "Crypto heatmap",
        "data-countdown",
        "Risk-off",
    ):
        assert marker in html
    for char in DASH_CHARS:
        assert char not in html

    match = re.search(
        r'<script id="dashboard-data" type="application/json">(.*?)</script>',
        html,
        re.S,
    )
    assert match is not None
    embedded = json.loads(match.group(1).replace("<\\/", "</"))
    assert len(embedded["context"]["news"]) == 74
    assert len(embedded["context"]["heatmap"]["coins"]) == 25

    parser = HTMLParser()
    parser.feed(html)
    parser.close()

    out = tmp_path / "dashboard.html"
    path = generate_dashboard(data, out)
    assert path.read_text(encoding="utf-8") == html
