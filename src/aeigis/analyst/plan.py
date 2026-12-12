"""Turn a confirmed SMC setup into a complete, risk-approved trade plan.

The SMC engine decides *if* there is a setup. This module maps that setup to
entry/stop/target levels (reusing the production backtest mapper), then asks the
existing deterministic risk engine for the authoritative size, monetary risk and
effective R:R. It adds an invalidation rule and a news-context note.

No order is placed anywhere in this package: the plan is delivered as a
research/paper alert only.
"""
from __future__ import annotations

import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Sequence

from aeigis.backtest.config import BacktestConfig, ExecutionConfig
from aeigis.backtest.proposals import TradeProposal, build_proposal
from aeigis.backtest.regime import SessionTag, tag_session
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec
from aeigis.contracts.timestamps import ensure_utc
from aeigis.risk import (
    NewsEvent,
    RiskConfig,
    RiskDecision,
    RiskRequest,
    evaluate,
    impact_rank,
    instrument_currencies,
    news_risk,
)
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import Bias, Direction
from aeigis.smc.models import AnalysisBundle

MAJOR_NEWS_KEYWORDS = (
    "NFP",
    "NONFARM",
    "NON-FARM",
    "NON FARM",
    "PAYROLL",
    "CPI",
    "CONSUMER PRICE",
    "FOMC",
    "FEDERAL FUNDS",
    "INTEREST RATE DECISION",
    "RATE DECISION",
)

NEWS_UNAVAILABLE = "Calendar unavailable. Verify NFP/CPI/FOMC times manually."


@dataclass(frozen=True)
class TradePlan:
    """A ready-to-execute research/paper trade plan (never an order)."""

    symbol: str
    display_name: str
    chart_symbol: str
    venue: Venue
    direction: Direction
    side: Side
    setup_timeframe: Timeframe
    h4_bias: Bias
    entry: Decimal
    stop_loss: Decimal
    take_profit: Decimal
    size: Decimal
    risk_amount: Decimal
    risk_pct: Decimal
    account_balance: Decimal
    reward_multiple: Decimal
    rr: Decimal
    invalidation: str
    reason: str
    news_note: str
    chart_url: str
    setup_id: str
    proposal_id: str
    ob_low: Decimal
    ob_high: Decimal
    as_of: datetime
    trend: str = ""
    session: str = ""
    setup_type: str = ""
    why: str = ""
    valid_until: Optional[datetime] = None
    approved: bool = True
    risk_decision: Optional[RiskDecision] = field(
        default=None, repr=False, compare=False
    )
    backtest_config: Optional[BacktestConfig] = field(
        default=None, repr=False, compare=False
    )

    @property
    def direction_label(self) -> str:
        return self.direction.value

    @property
    def side_label(self) -> str:
        return self.side.value


def chart_url(
    dashboard_base: str, chart_symbol: str, timeframe: Timeframe
) -> str:
    """Deep link to the live dashboard chart for one symbol and timeframe."""
    base = (dashboard_base or "").rstrip("/")
    query = urllib.parse.urlencode(
        {"symbol": chart_symbol, "tf": timeframe.value}
    )
    return f"{base}/?{query}"


def _major_nearby(
    events: Sequence[NewsEvent],
    currencies: Sequence[str],
    moment: datetime,
    window_minutes: int,
) -> Optional[NewsEvent]:
    from datetime import timedelta

    window = timedelta(minutes=max(int(window_minutes), 60))
    wanted = {code.upper() for code in currencies}
    nearby: list[NewsEvent] = []
    for event in events:
        if event.currency.upper() not in wanted:
            continue
        if impact_rank(event.impact) < impact_rank("High"):
            continue
        if abs(moment - ensure_utc(event.scheduled_at)) > window:
            continue
        title = event.title.upper()
        if any(keyword in title for keyword in MAJOR_NEWS_KEYWORDS):
            nearby.append(event)
    if not nearby:
        return None
    nearby.sort(key=lambda item: abs(moment - item.scheduled_at))
    return nearby[0]


def build_news_note(
    symbol: str,
    events: Optional[Sequence[NewsEvent]],
    moment: datetime,
    *,
    window_minutes: int = 30,
    min_impact: str = "High",
) -> str:
    """Deterministic news context, including an NFP/CPI/FOMC window warning."""
    at = ensure_utc(moment)
    rows = tuple(events or ())
    currencies = instrument_currencies(symbol)
    codes = ", ".join(currencies) if currencies else symbol
    if not rows:
        return NEWS_UNAVAILABLE

    result = news_risk(
        rows,
        currencies,
        at,
        window_minutes=window_minutes,
        min_impact=min_impact,
    )
    if result.blocked and result.conflicts:
        first = result.conflicts[0]
        return (
            f"{first.impact.upper()} impact {first.currency} {first.title} at "
            f"{_time_label(first.scheduled_at)} is inside +/-{window_minutes} "
            f"min. Consider standing aside."
        )

    major = _major_nearby(rows, currencies, at, window_minutes)
    if major is not None:
        return (
            f"{major.title} ({major.currency}) at "
            f"{_time_label(major.scheduled_at)} is near the +/-{window_minutes} "
            f"min window. Check the calendar before entry."
        )
    return (
        f"No NFP/CPI/FOMC high impact event within +/-{window_minutes} min "
        f"for {codes or symbol}."
    )


def _time_label(value: datetime) -> str:
    return ensure_utc(value).astimezone(timezone.utc).strftime(
        "%Y-%m-%d %H:%M UTC"
    )


def _money(value: Decimal) -> Decimal:
    return Decimal(value).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _invalidation(setup, stop_loss: Decimal) -> str:
    if setup.direction is Direction.BULLISH:
        return (
            f"Invalid if price closes below order block {setup.ob_low} or the "
            f"stop at {stop_loss} is hit. The order block {setup.ob_low} to "
            f"{setup.ob_high} must stay fresh."
        )
    return (
        f"Invalid if price closes above order block {setup.ob_high} or the "
        f"stop at {stop_loss} is hit. The order block {setup.ob_low} to "
        f"{setup.ob_high} must stay fresh."
    )


_SESSION_NAMES = {
    SessionTag.ASIA: "Asia",
    SessionTag.LONDON: "London",
    SessionTag.NEW_YORK: "New York",
    SessionTag.OFF_HOURS: "Off hours",
}


def _session_name(moment: datetime) -> str:
    return _SESSION_NAMES.get(tag_session(moment), "Off hours")


def _setup_type(setup) -> str:
    return f"{setup.timeframe.value} BOS order block retest"


def _why(setup) -> str:
    """A plain-English one-liner derived from the first concrete setup reason."""
    for reason in setup.reasons:
        text = " ".join(str(reason).split())
        if not text:
            continue
        text = text.split(" at ")[0].strip().rstrip(".")
        if text:
            return f"{text}, entering on the order block retest."
    return f"{setup.timeframe.value} BOS setup, entering on the order block retest."


def analyst_risk_config(
    *,
    risk_pct: Decimal,
    news_filter_enabled: bool = False,
    news_window_minutes: int = 30,
    news_min_impact: str = "High",
) -> RiskConfig:
    """Risk config used by the delivery layer.

    Strategy/limit semantics stay in ``aeigis.risk``; this only supplies the
    user's per-trade risk percentage and the optional news gate.
    """
    return RiskConfig(
        risk_per_trade_pct=risk_pct,
        news_filter_enabled=news_filter_enabled,
        news_window_minutes=news_window_minutes,
        news_min_impact=news_min_impact,
    )


def build_plan(
    bundle: AnalysisBundle,
    closed_m5: Sequence[Candle],
    spec: SymbolSpec,
    *,
    balance: Decimal,
    risk_pct: Decimal,
    as_of: datetime,
    display_name: Optional[str] = None,
    chart_symbol: Optional[str] = None,
    dashboard_base: str = "",
    config: Optional[BacktestConfig] = None,
    smc_config: Optional[SMCConfig] = None,
    news_events: Optional[Sequence[NewsEvent]] = None,
    news_filter_enabled: bool = False,
    news_window_minutes: int = 30,
    news_min_impact: str = "High",
    spread: Optional[Decimal] = None,
    slippage_per_side: Decimal = Decimal("0"),
    reward_multiple: Decimal = Decimal("2.5"),
    sl_buffer: Decimal = Decimal("0"),
    venue: Optional[Venue] = None,
) -> Optional[TradePlan]:
    """Return a risk-approved plan, or ``None`` when there is no valid trade."""
    setup = bundle.setup
    confirmation = bundle.confirmation
    if setup is None or confirmation is None:
        return None
    balance = Decimal(str(balance))
    risk_pct = Decimal(str(risk_pct))
    slippage_per_side = Decimal(str(slippage_per_side))
    reward_multiple = Decimal(str(reward_multiple))
    sl_buffer = Decimal(str(sl_buffer))
    if not setup.valid or not confirmation.entry_confirmed:
        return None
    valid_m5 = [candle for candle in closed_m5 if candle.is_closed]
    if not valid_m5:
        return None

    moment = ensure_utc(as_of)
    if moment > ensure_utc(setup.valid_until):
        return None

    resolved_venue = venue or spec.venue
    if config is None:
        execution = ExecutionConfig(
            reward_multiple=reward_multiple,
            sl_buffer=sl_buffer,
            slippage_per_side=slippage_per_side,
        )
        config = BacktestConfig(
            initial_balance=balance,
            risk=analyst_risk_config(
                risk_pct=risk_pct,
                news_filter_enabled=news_filter_enabled,
                news_window_minutes=news_window_minutes,
                news_min_impact=news_min_impact,
            ),
            execution=execution,
            smc=smc_config or SMCConfig(),
        )

    proposal: Optional[TradeProposal] = build_proposal(
        bundle, valid_m5, config, venue=resolved_venue
    )
    if proposal is None:
        return None

    request = RiskRequest(
        symbol=proposal.symbol,
        venue=proposal.venue,
        side=proposal.side,
        entry_price=proposal.entry_price,
        stop_loss=proposal.stop_loss,
        take_profit=proposal.take_profit,
        spec=spec,
        equity=balance,
        balance=balance,
        free_margin=balance,
        peak_equity=balance,
        open_positions=(),
        session_time=moment,
        market_data_time=moment,
        data_complete=True,
        spread=spread,
        commission_per_lot=spec.commission_per_lot,
        slippage_per_side=slippage_per_side,
        news_events=tuple(news_events or ()),
    )
    decision = evaluate(request, config.risk)
    if not decision.approved or decision.final_volume is None:
        return None

    risk_amount = _money(balance * risk_pct / Decimal("100"))
    rr = decision.effective_rr or decision.gross_rr
    if rr is None:
        risk_price = abs(proposal.entry_price - proposal.stop_loss)
        reward_price = abs(proposal.take_profit - proposal.entry_price)
        rr = (reward_price / risk_price) if risk_price > 0 else Decimal("0")

    resolved_chart = chart_symbol or proposal.symbol
    note = build_news_note(
        resolved_chart,
        news_events,
        moment,
        window_minutes=news_window_minutes,
        min_impact=news_min_impact,
    )
    reasons = list(setup.reasons[:3])
    reasons.append(
        f"Risk engine approved with {decision.final_volume} size "
        f"({decision.effective_rr or decision.gross_rr} R:R)."
    )
    return TradePlan(
        symbol=proposal.symbol,
        display_name=display_name or resolved_chart or proposal.symbol,
        chart_symbol=resolved_chart,
        venue=proposal.venue,
        direction=setup.direction,
        side=proposal.side,
        setup_timeframe=setup.timeframe,
        h4_bias=bundle.bias.bias,
        entry=proposal.entry_price,
        stop_loss=proposal.stop_loss,
        take_profit=proposal.take_profit,
        size=decision.final_volume,
        risk_amount=risk_amount,
        risk_pct=risk_pct,
        account_balance=balance,
        reward_multiple=config.execution.reward_multiple,
        rr=rr,
        invalidation=_invalidation(setup, proposal.stop_loss),
        reason=" | ".join(reasons),
        news_note=note,
        chart_url=chart_url(dashboard_base, resolved_chart, setup.timeframe),
        setup_id=setup.setup_id,
        proposal_id=proposal.proposal_id,
        ob_low=setup.ob_low,
        ob_high=setup.ob_high,
        as_of=moment,
        trend=bundle.structure.trend.value,
        session=_session_name(moment),
        setup_type=_setup_type(setup),
        why=_why(setup),
        valid_until=ensure_utc(setup.valid_until),
        risk_decision=decision,
        backtest_config=config,
    )


# Friendly aliases for callers that prefer explicit names.
build_trade_plan = build_plan
