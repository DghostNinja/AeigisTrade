"""Plan construction reuses the production SMC mapper and risk engine."""
from __future__ import annotations

import dataclasses
from decimal import Decimal

from aeigis.analyst.plan import build_news_note, chart_url
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.smc.enums import Bias, Direction
from tests.unit.analyst_fixtures import (
    build_bundle_and_spec,
    make_plan,
    news_event,
    require_plan,
)
from tests.unit.backtest_fixtures import ENTRY_CLOSE, signal_dataset
from tests.unit.risk_fixtures import make_spec
from tests.unit.smc_fixtures import cfg
from aeigis.smc.mtf import analyze
from aeigis.smc.utils import closed_candles


def test_plan_builds_from_fixture_setup_with_risk_engine() -> None:
    plan = require_plan()

    assert plan.approved is True
    assert plan.direction is Direction.BULLISH
    assert plan.side is Side.LONG
    assert plan.h4_bias is Bias.BULLISH
    assert plan.setup_timeframe is Timeframe.M15
    assert plan.entry > plan.stop_loss
    assert plan.take_profit > plan.entry
    assert plan.size == plan.risk_decision.final_volume
    assert plan.size > 0
    assert plan.risk_amount == Decimal("100.00")
    assert plan.risk_pct == Decimal("1")
    assert plan.account_balance == Decimal("10000")
    assert plan.rr >= Decimal("2")
    assert "order block" in plan.invalidation.lower()
    assert "Risk engine approved" in plan.reason
    assert plan.setup_id in plan.proposal_id


def test_plan_uses_last_closed_m5_close_as_entry() -> None:
    bundle, item, spec = build_bundle_and_spec()
    plan = make_plan()
    assert plan is not None
    assert plan.entry == closed_candles(item.m5, ENTRY_CLOSE)[-1].close


def test_missing_confirmation_returns_no_plan() -> None:
    bundle, item, spec = build_bundle_and_spec()
    without_confirmation = dataclasses.replace(bundle, confirmation=None)
    plan = make_plan()
    assert plan is not None
    from aeigis.analyst.plan import build_plan

    assert (
        build_plan(
            without_confirmation,
            closed_candles(item.m5, ENTRY_CLOSE),
            spec,
            balance=Decimal("10000"),
            risk_pct=Decimal("1"),
            as_of=ENTRY_CLOSE,
            spread=Decimal("0"),
            venue=Venue.DERIV,
        )
        is None
    )


def test_risk_rejection_returns_no_plan() -> None:
    # A 1.0 reward multiple cannot satisfy the default 1:2 minimum.
    assert make_plan(reward_multiple=Decimal("1")) is None


def test_high_impact_news_window_blocks_when_filter_enabled() -> None:
    event = news_event()
    assert make_plan(news_events=(event,), news_filter_enabled=True) is None


def test_news_note_warns_about_nfp_cpi_fomc() -> None:
    event = news_event(title="Nonfarm Payrolls", minutes=10)
    note = build_news_note(
        "EUR/USD", (event,), ENTRY_CLOSE, window_minutes=30
    )
    assert "Nonfarm Payrolls" in note
    assert "+/-30" in note
    assert "\u2013" not in note and "\u2014" not in note


def test_news_note_fails_open_without_calendar() -> None:
    note = build_news_note("EUR/USD", (), ENTRY_CLOSE)
    assert "Calendar unavailable" in note


def test_chart_url_is_symbol_and_timeframe_specific() -> None:
    url = chart_url("http://127.0.0.1:8787", "EUR/USD", Timeframe.M15)
    assert url == "http://127.0.0.1:8787/?symbol=EUR%2FUSD&tf=M15"
