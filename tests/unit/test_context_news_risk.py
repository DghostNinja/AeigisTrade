"""Deterministic news-window math and its risk-engine gate."""
from __future__ import annotations

from datetime import timedelta

from aeigis.risk import evaluate, news_risk
from aeigis.risk.news import NewsEvent, instrument_currencies
from tests.unit.risk_fixtures import (
    NOW,
    check,
    make_config,
    make_request,
)


def _event(offset_minutes: int = 0, **overrides) -> NewsEvent:
    values = {
        "title": "CPI m/m",
        "currency": "USD",
        "scheduled_at": NOW + timedelta(minutes=offset_minutes),
        "impact": "High",
        "forecast": "0.2%",
        "previous": "0.3%",
    }
    values.update(overrides)
    return NewsEvent(**values)


def test_instrument_currencies_parses_pairs_and_crypto() -> None:
    assert instrument_currencies("EUR/USD") == ("EUR", "USD")
    assert instrument_currencies("BTC/USDT:USDT") == ("BTC", "USDT")
    assert instrument_currencies("GBPJPY") == ("GBP", "JPY")
    assert instrument_currencies("") == ()


def test_event_at_timestamp_blocks() -> None:
    result = news_risk([_event(0)], ("EUR", "USD"), NOW)
    assert result.blocked is True
    assert result.data_available is True
    assert result.conflicts


def test_window_is_inclusive_on_before_and_after_edges() -> None:
    before_edge = news_risk([_event(-30)], ("EUR", "USD"), NOW)
    after_edge = news_risk([_event(30)], ("EUR", "USD"), NOW)
    assert before_edge.blocked is True
    assert after_edge.blocked is True


def test_outside_window_passes() -> None:
    before = news_risk([_event(-31)], ("EUR", "USD"), NOW)
    after = news_risk([_event(31)], ("EUR", "USD"), NOW)
    assert before.blocked is False
    assert after.blocked is False
    assert "no High-impact event" in before.detail


def test_window_is_configurable() -> None:
    assert news_risk([_event(10)], ("EUR", "USD"), NOW, window_minutes=5).blocked is False
    assert news_risk([_event(10)], ("EUR", "USD"), NOW, window_minutes=10).blocked is True


def test_impact_threshold_and_currency_filter_apply() -> None:
    medium = _event(0, impact="Medium")
    assert news_risk([medium], ("EUR", "USD"), NOW, min_impact="High").blocked is False
    assert news_risk([medium], ("EUR", "USD"), NOW, min_impact="Medium").blocked is True
    unrelated = _event(0, currency="JPY")
    assert news_risk([unrelated], ("EUR", "USD"), NOW).blocked is False


def test_missing_calendar_fails_open_with_note() -> None:
    result = news_risk([], ("EUR", "USD"), NOW)
    assert result.blocked is False
    assert result.data_available is False
    assert "failing open" in result.detail


def test_risk_engine_blocks_inside_high_impact_window() -> None:
    config = make_config(news_filter_enabled=True)
    decision = evaluate(
        make_request(session_time=NOW, news_events=(_event(0),)), config
    )
    assert not decision.approved
    news_check = check(decision, "NEWS_RISK")
    assert news_check.passed is False
    assert any(reason.startswith("NEWS_RISK:") for reason in decision.reasons)


def test_risk_engine_passes_outside_window() -> None:
    config = make_config(news_filter_enabled=True)
    decision = evaluate(
        make_request(session_time=NOW, news_events=(_event(31),)), config
    )
    assert decision.approved
    assert check(decision, "NEWS_RISK").passed is True


def test_risk_engine_passes_when_calendar_is_missing() -> None:
    config = make_config(news_filter_enabled=True)
    decision = evaluate(make_request(session_time=NOW), config)
    assert decision.approved
    news_check = check(decision, "NEWS_RISK")
    assert news_check.passed is True
    assert "failing open" in news_check.detail


def test_risk_engine_news_check_can_be_disabled() -> None:
    decision = evaluate(
        make_request(session_time=NOW, news_events=(_event(0),)),
        make_config(news_filter_enabled=False),
    )
    assert decision.approved
    assert "disabled" in check(decision, "NEWS_RISK").detail


def test_risk_engine_respects_impact_and_custom_window() -> None:
    medium = evaluate(
        make_request(session_time=NOW, news_events=(_event(0, impact="Medium"),)),
        make_config(news_filter_enabled=True, news_min_impact="High"),
    )
    assert medium.approved

    custom = evaluate(
        make_request(session_time=NOW, news_events=(_event(10),)),
        make_config(news_filter_enabled=True, news_window_minutes=5),
    )
    assert custom.approved


def test_risk_config_bridge_reads_context_settings() -> None:
    from aeigis.config.settings import Settings
    from aeigis.context.config import risk_config_from_settings

    config = risk_config_from_settings(
        Settings(
            news_filter_enabled=True,
            news_window_minutes=15,
            news_min_impact="Medium",
        )
    )
    assert config.news_filter_enabled is True
    assert config.news_window_minutes == 15
    assert config.news_min_impact == "Medium"
    assert config.risk_per_trade_pct == make_config().risk_per_trade_pct
