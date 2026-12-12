"""Shared fixtures for the analyst delivery-layer tests (no network)."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.analyst.plan import TradePlan, build_plan
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.risk import NewsEvent
from aeigis.smc.models import AnalysisBundle
from aeigis.smc.mtf import analyze
from aeigis.smc.utils import closed_candles
from tests.unit.backtest_fixtures import ENTRY_CLOSE, signal_dataset
from tests.unit.risk_fixtures import make_spec
from tests.unit.smc_fixtures import cfg

UTC = timezone.utc


def build_bundle_and_spec() -> tuple[AnalysisBundle, object, object]:
    dataset = signal_dataset()
    item = dataset.symbols[0]
    bundle = analyze(
        item.symbol,
        item.h4,
        item.m15,
        item.m5,
        cfg(),
        as_of=ENTRY_CLOSE,
        spread_ok=True,
    )
    spec = make_spec(symbol=item.symbol, venue=Venue.DERIV)
    return bundle, item, spec


def make_plan(
    *,
    news_events: Optional[Sequence[NewsEvent]] = None,
    news_filter_enabled: bool = False,
    reward_multiple: Decimal = Decimal("2.5"),
    risk_pct: Decimal = Decimal("1"),
    balance: Decimal = Decimal("10000"),
    **overrides,
) -> Optional[TradePlan]:
    bundle, item, spec = build_bundle_and_spec()
    return build_plan(
        bundle,
        closed_candles(item.m5, ENTRY_CLOSE),
        spec,
        balance=balance,
        risk_pct=risk_pct,
        as_of=ENTRY_CLOSE,
        display_name=item.symbol,
        chart_symbol=item.symbol,
        dashboard_base="http://127.0.0.1:8787",
        smc_config=cfg(),
        news_events=news_events,
        news_filter_enabled=news_filter_enabled,
        spread=Decimal("0"),
        reward_multiple=reward_multiple,
        venue=Venue.DERIV,
        **overrides,
    )


def require_plan(**kwargs) -> TradePlan:
    plan = make_plan(**kwargs)
    assert plan is not None
    return plan


def news_event(
    *,
    title: str = "Nonfarm Payrolls",
    currency: str = "USD",
    minutes: int = 10,
    impact: str = "High",
) -> NewsEvent:
    from datetime import timedelta

    return NewsEvent(
        title=title,
        currency=currency,
        scheduled_at=ENTRY_CLOSE + timedelta(minutes=minutes),
        impact=impact,
    )
