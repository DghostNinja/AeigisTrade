"""Independent deterministic risk engine (Phase 4).

``evaluate`` is a pure function of an explicit ``RiskRequest`` and a frozen
``RiskConfig``. It uses no clock, network, randomness, SMC output or LLM. The
same inputs and configuration always produce a byte-identical decision.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal, ROUND_DOWN, localcontext
from typing import Optional

from aeigis.contracts.enums import Side
from aeigis.risk.config import RiskConfig
from aeigis.risk.enums import CheckSeverity, RiskOutcome
from aeigis.risk.hashing import stable_hash
from aeigis.risk.news import instrument_currencies, news_risk
from aeigis.risk.models import (
    ExposureSnapshot,
    RiskCheck,
    RiskCosts,
    RiskDecision,
    RiskRequest,
    TradeOutcome,
)

ZERO = Decimal("0")
ONE = Decimal("1")
#: Minimum stop distance in ticks. A structure stop that lands at or inside the
#: entry produces an unexecutable plan, so it is rejected rather than opened.
#: Kept as a module constant so ``config_hash`` (and the golden fixtures) stay
#: stable.
MIN_STOP_TICKS = Decimal("10")
HUNDRED = Decimal("100")
VOLUME_QUANTUM = Decimal("0.00000001")


def _trailing_losses(outcomes: tuple[TradeOutcome, ...]) -> int:
    count = 0
    for outcome in reversed(outcomes):
        if outcome.won:
            break
        count += 1
    return count


def _session_allowed(config: RiskConfig, moment) -> tuple[bool, str]:
    if not config.trading_sessions:
        return True, "no session restriction configured (24/7)"
    if any(window.contains(moment) for window in config.trading_sessions):
        return True, f"{moment.isoformat()} inside a configured session"
    return False, f"{moment.isoformat()} outside all configured sessions"


def _estimate_existing_exposure(request: RiskRequest) -> Decimal:
    total = ZERO
    for position in request.open_positions:
        contract_size = (
            request.spec.contract_size
            if position.symbol == request.symbol
            else ONE
        )
        total += position.volume * position.entry_price * contract_size
    return total


def evaluate(
    request: RiskRequest, config: Optional[RiskConfig] = None
) -> RiskDecision:
    cfg = config if config is not None else RiskConfig()
    input_hash = stable_hash(request.model_dump(mode="json"))
    checks: list[RiskCheck] = []

    def add(
        check_id: str,
        name: str,
        passed: bool,
        detail: str,
        observed: Optional[str] = None,
        limit: Optional[str] = None,
    ) -> None:
        checks.append(
            RiskCheck(
                check_id=check_id,
                name=name,
                passed=bool(passed),
                severity=CheckSeverity.BLOCK,
                detail=detail,
                observed=observed,
                limit=limit,
            )
        )

    add(
        "kill_switch",
        "Kill switch disarmed",
        not request.kill_switch,
        "kill switch is armed; all trading is blocked"
        if request.kill_switch
        else "kill switch is not armed",
        observed=str(request.kill_switch),
        limit="False",
    )

    spec_match = (
        request.spec.symbol == request.symbol and request.spec.venue == request.venue
    )
    add(
        "spec_match",
        "Instrument specification matches proposal",
        spec_match,
        f"spec {request.spec.symbol}/{request.spec.venue.value} vs request "
        f"{request.symbol}/{request.venue.value}",
    )
    spec_ok = (
        spec_match
        and request.spec.tick_size > ZERO
        and request.spec.contract_size > ZERO
    )
    add(
        "instrument_spec",
        "Instrument specification usable for sizing",
        spec_ok,
        f"tick_size={request.spec.tick_size} contract_size={request.spec.contract_size}",
        limit="tick_size>0 and contract_size>0",
    )

    if request.market_data_time is None:
        fresh = False
        freshness_detail = "market data timestamp is missing"
    else:
        delta = request.session_time - request.market_data_time
        max_age = timedelta(seconds=cfg.max_data_age_seconds)
        fresh = timedelta(0) <= delta <= max_age
        freshness_detail = (
            f"market data age {delta.total_seconds():.3f}s vs max "
            f"{cfg.max_data_age_seconds}s"
        )
    add(
        "data_freshness",
        "Market data is fresh",
        fresh,
        freshness_detail,
        limit=f"<= {cfg.max_data_age_seconds}s",
    )
    add(
        "data_completeness",
        "Market data is complete",
        request.data_complete,
        "market data marked complete"
        if request.data_complete
        else "market data marked incomplete",
        observed=str(request.data_complete),
        limit="True",
    )

    if cfg.news_filter_enabled:
        news_result = news_risk(
            request.news_events,
            instrument_currencies(request.symbol),
            request.session_time,
            window_minutes=cfg.news_window_minutes,
            min_impact=cfg.news_min_impact,
        )
        news_ok = not news_result.blocked
        news_detail = news_result.detail
    else:
        news_ok = True
        news_detail = "news filter disabled by config"
    add(
        "NEWS_RISK",
        "No blocking economic-calendar event in the trade window",
        news_ok,
        news_detail,
        observed=(
            "blocked" if not news_ok else "clear"
        ),
        limit=(
            f"{cfg.news_min_impact} within +/-{cfg.news_window_minutes} minutes"
        ),
    )

    session_ok, session_detail = _session_allowed(cfg, request.session_time)
    add("trading_session", "Trading session is allowed", session_ok, session_detail)

    entry = request.entry_price
    stop_loss = request.stop_loss
    take_profit = request.take_profit

    sl_present = stop_loss is not None
    add(
        "stop_loss_present",
        "Stop loss is present",
        sl_present or not cfg.require_stop_loss,
        "stop loss present"
        if sl_present
        else "stop loss is missing",
        observed=str(stop_loss),
        limit="required",
    )

    if stop_loss is None:
        sl_side_ok = False
        sl_side_detail = "stop loss is missing"
    elif request.side is Side.LONG:
        sl_side_ok = stop_loss < entry
        sl_side_detail = f"LONG stop {stop_loss} must be below entry {entry}"
    else:
        sl_side_ok = stop_loss > entry
        sl_side_detail = f"SHORT stop {stop_loss} must be above entry {entry}"
    add("stop_loss_side", "Stop loss is on the correct side", sl_side_ok, sl_side_detail)

    # A stop at or inside the entry is not a trade: it is dead on arrival and the
    # plan cannot be executed. Require a real distance of at least
    # ``MIN_STOP_TICKS`` ticks so a degenerate structure stop is rejected instead
    # of being opened and instantly stopped out at break even.
    if stop_loss is None:
        stop_distance_ok = False
        stop_distance_detail = "stop loss is missing"
        stop_distance_observed = None
    else:
        minimum_stop = MIN_STOP_TICKS * request.spec.tick_size
        distance = abs(entry - stop_loss)
        stop_distance_ok = distance >= minimum_stop
        stop_distance_detail = (
            f"stop distance {distance} must be at least {minimum_stop} "
            f"({MIN_STOP_TICKS} ticks)"
        )
        stop_distance_observed = str(distance)
    add(
        "stop_distance",
        "Stop is far enough from entry",
        stop_distance_ok,
        stop_distance_detail,
        observed=stop_distance_observed,
        limit=f"{MIN_STOP_TICKS} ticks",
    )

    tp_present = take_profit is not None
    add(
        "take_profit_present",
        "Take profit is present",
        tp_present,
        "take profit present" if tp_present else "take profit is missing",
        observed=str(take_profit),
        limit="required",
    )

    if take_profit is None:
        tp_side_ok = False
        tp_side_detail = "take profit is missing"
    elif request.side is Side.LONG:
        tp_side_ok = take_profit > entry
        tp_side_detail = f"LONG target {take_profit} must be above entry {entry}"
    else:
        tp_side_ok = take_profit < entry
        tp_side_detail = f"SHORT target {take_profit} must be below entry {entry}"
    add(
        "take_profit_side",
        "Take profit is beyond entry",
        tp_side_ok,
        tp_side_detail,
    )

    spread = (
        request.spread
        if request.spread is not None
        else (request.spec.spread_typical or ZERO)
    )
    slippage = request.slippage_per_side
    commission = (
        request.commission_per_lot
        if request.commission_per_lot is not None
        else ZERO
    )
    cost_price = spread + slippage + slippage

    risk_price = (
        abs(entry - stop_loss)
        if stop_loss is not None and stop_loss != entry
        else None
    )
    reward_price = (
        abs(take_profit - entry)
        if take_profit is not None and take_profit != entry
        else None
    )

    with localcontext() as ctx:
        ctx.prec = 50

        effective_risk_price = (
            risk_price + cost_price if risk_price is not None else None
        )
        effective_reward_price = (
            reward_price - cost_price if reward_price is not None else None
        )
        gross_rr = (
            reward_price / risk_price
            if risk_price is not None
            and risk_price > ZERO
            and reward_price is not None
            else None
        )
        effective_rr = (
            effective_reward_price / effective_risk_price
            if effective_risk_price is not None
            and effective_risk_price > ZERO
            and effective_reward_price is not None
            else None
        )

        rr_ok = effective_rr is not None and effective_rr >= cfg.min_rr
        add(
            "risk_reward",
            "Effective risk-to-reward meets minimum",
            rr_ok,
            f"effective R:R {effective_rr} vs minimum {cfg.min_rr}"
            if effective_rr is not None
            else "effective R:R cannot be computed",
            observed=str(effective_rr),
            limit=str(cfg.min_rr),
        )

        target_risk = request.equity * cfg.risk_per_trade_pct / HUNDRED
        tick_value_per_price = (
            request.spec.tick_value / request.spec.tick_size if spec_ok else None
        )
        risk_per_lot: Optional[Decimal] = None
        raw_volume: Optional[Decimal] = None
        if (
            spec_ok
            and effective_risk_price is not None
            and tick_value_per_price is not None
        ):
            risk_per_lot = (
                effective_risk_price * tick_value_per_price + commission * 2
            )
            if risk_per_lot > ZERO:
                raw_volume = target_risk / risk_per_lot

        step = (
            request.spec.volume_step
            if request.spec.volume_step is not None
            and request.spec.volume_step > ZERO
            else None
        )

        def floor_volume(value: Decimal) -> Decimal:
            if step is not None:
                return (
                    value / step
                ).to_integral_value(rounding=ROUND_DOWN) * step
            return value.quantize(VOLUME_QUANTUM, rounding=ROUND_DOWN)

        min_volume = (
            request.spec.min_volume
            if request.spec.min_volume is not None
            else (step if step is not None else VOLUME_QUANTUM)
        )
        max_volume = request.spec.max_volume

        candidate_volume = floor_volume(raw_volume) if raw_volume is not None else None
        if (
            candidate_volume is not None
            and max_volume is not None
            and candidate_volume > max_volume
        ):
            candidate_volume = floor_volume(max_volume)

        volume_min_ok = (
            candidate_volume is not None
            and candidate_volume > ZERO
            and candidate_volume >= min_volume
        )
        volume_max_ok = candidate_volume is not None and (
            max_volume is None or candidate_volume <= max_volume
        )
        volume_step_ok = candidate_volume is not None and (
            step is None or candidate_volume % step == ZERO
        )
        final_volume = (
            candidate_volume
            if volume_min_ok and volume_max_ok and volume_step_ok
            else None
        )

        add(
            "volume_step",
            "Volume respects the contract volume step",
            volume_step_ok,
            f"candidate {candidate_volume} vs step {step}",
            observed=str(candidate_volume),
            limit=str(step),
        )
        add(
            "volume_min",
            "Volume meets the contract minimum",
            volume_min_ok,
            f"candidate {candidate_volume} vs min {min_volume}",
            observed=str(candidate_volume),
            limit=str(min_volume),
        )
        add(
            "volume_max",
            "Volume is within the contract maximum",
            volume_max_ok,
            f"candidate {candidate_volume} vs max {max_volume}",
            observed=str(candidate_volume),
            limit=str(max_volume),
        )

        monetary_risk = (
            final_volume * risk_per_lot
            if final_volume is not None and risk_per_lot is not None
            else None
        )
        risk_pct_of_equity = (
            monetary_risk / request.equity * HUNDRED
            if monetary_risk is not None
            else None
        )
        risk_budget_ok = (
            monetary_risk is not None and monetary_risk <= target_risk
        )
        add(
            "risk_budget",
            "Monetary risk is within the per-trade budget",
            risk_budget_ok,
            f"monetary risk {monetary_risk} vs budget {target_risk}",
            observed=str(monetary_risk),
            limit=str(target_risk),
        )

        volume_for_cost = final_volume if final_volume is not None else ZERO
        if tick_value_per_price is not None:
            spread_cost = volume_for_cost * tick_value_per_price * spread
            slippage_cost = (
                volume_for_cost * tick_value_per_price * slippage * 2
            )
        else:
            spread_cost = ZERO
            slippage_cost = ZERO
        commission_cost = volume_for_cost * commission * 2
        total_cost = spread_cost + slippage_cost + commission_cost
        costs = RiskCosts(
            spread_price=spread,
            slippage_price_per_side=slippage,
            commission_per_lot=commission,
            spread_cost=spread_cost,
            slippage_cost=slippage_cost,
            commission_cost=commission_cost,
            total_cost=total_cost,
        )

        existing_exposure = (
            request.existing_exposure
            if request.existing_exposure is not None
            else _estimate_existing_exposure(request)
        )
        proposed_notional = (
            final_volume * request.spec.contract_size * entry
            if final_volume is not None
            else ZERO
        )
        total_exposure = existing_exposure + proposed_notional
        max_exposure = request.equity * cfg.max_total_exposure_pct / HUNDRED

    exposure = ExposureSnapshot(
        existing=existing_exposure,
        proposed=proposed_notional,
        total=total_exposure,
        max_allowed=max_exposure,
        pct_of_equity=(
            total_exposure / request.equity * HUNDRED
            if request.equity > ZERO
            else ZERO
        ),
    )
    add(
        "max_exposure",
        "Total exposure is within the configured maximum",
        total_exposure <= max_exposure,
        f"total exposure {total_exposure} vs max {max_exposure}",
        observed=str(total_exposure),
        limit=str(max_exposure),
    )

    open_count = len(request.open_positions)
    add(
        "max_concurrent",
        "Concurrent positions are within the limit",
        open_count < cfg.max_concurrent_positions,
        f"open positions {open_count} vs max {cfg.max_concurrent_positions}",
        observed=str(open_count),
        limit=str(cfg.max_concurrent_positions),
    )

    relevant_groups = [
        (name, symbols)
        for name, symbols in cfg.correlation_groups.items()
        if request.symbol in symbols
    ]
    if not relevant_groups:
        correlated_ok = True
        correlated_detail = f"{request.symbol} is not in a correlation group"
    else:
        counts = []
        for name, symbols in relevant_groups:
            count = sum(
                1 for position in request.open_positions if position.symbol in symbols
            )
            counts.append((name, count))
        highest = max(count for _, count in counts)
        correlated_ok = highest < cfg.max_correlated_positions
        correlated_detail = (
            f"correlated open positions {counts} vs limit "
            f"{cfg.max_correlated_positions}"
        )
    add(
        "correlated_positions",
        "Correlated exposure is within the limit",
        correlated_ok,
        correlated_detail,
        limit=str(cfg.max_correlated_positions),
    )

    averaging_down = False
    averaging_detail = "no same-symbol same-side position"
    if cfg.forbid_averaging_down:
        for position in request.open_positions:
            if position.symbol != request.symbol or position.side is not request.side:
                continue
            if request.side is Side.LONG and entry < position.entry_price:
                averaging_down = True
                averaging_detail = (
                    f"LONG entry {entry} is below existing entry {position.entry_price}"
                )
                break
            if request.side is Side.SHORT and entry > position.entry_price:
                averaging_down = True
                averaging_detail = (
                    f"SHORT entry {entry} is above existing entry {position.entry_price}"
                )
                break
        if not averaging_down and not any(
            position.symbol == request.symbol and position.side is request.side
            for position in request.open_positions
        ):
            averaging_detail = "no same-symbol same-side position"
    else:
        averaging_detail = "averaging-down guard disabled"
    add(
        "no_averaging_down",
        "Proposal does not average down",
        not averaging_down,
        averaging_detail,
    )

    trailing_losses = _trailing_losses(request.recent_outcomes)
    add(
        "consecutive_losses",
        "Consecutive losses are below the protection threshold",
        trailing_losses < cfg.max_consecutive_losses,
        f"trailing losses {trailing_losses} vs max {cfg.max_consecutive_losses}",
        observed=str(trailing_losses),
        limit=str(cfg.max_consecutive_losses),
    )

    def _risk_normalized_comparison() -> tuple[bool, str, object, object]:
        """Compare monetary risk, never raw volume across instruments.

        A cross-symbol volume comparison is meaningless (0.13 BTC vs 10.28
        ETH), so the guard only blocks when the new monetary risk exceeds the
        previous trade's monetary risk. When a previous risk is unavailable we
        fall back to raw volume only for the same symbol; otherwise the guard
        is not applicable because an increase cannot be proven.
        """
        previous_risk = request.previous_trade_risk
        if previous_risk is not None and monetary_risk is not None:
            size_cap = previous_risk * Decimal("1.2")
            return (
                monetary_risk <= size_cap,
                f"new monetary risk {monetary_risk} vs previous "
                f"{previous_risk} (cap {size_cap}, 20% tolerance) after a loss",
                monetary_risk,
                previous_risk,
            )
        same_symbol = request.previous_trade_symbol == request.symbol
        if (
            previous_risk is None
            and same_symbol
            and request.previous_trade_volume is not None
            and final_volume is not None
        ):
            return (
                final_volume <= request.previous_trade_volume * Decimal("1.2"),
                f"new volume {final_volume} vs previous "
                f"{request.previous_trade_volume} on the same symbol after a loss",
                final_volume,
                request.previous_trade_volume,
            )
        return (
            True,
            "size increase after losses does not apply",
            monetary_risk,
            previous_risk,
        )

    if cfg.forbid_size_increase_after_losses and trailing_losses >= 1:
        size_after_loss_ok, size_after_loss_detail, observed_risk, limit_risk = (
            _risk_normalized_comparison()
        )
    else:
        size_after_loss_ok = True
        size_after_loss_detail = "size increase after losses does not apply"
        observed_risk = monetary_risk
        limit_risk = request.previous_trade_risk
    add(
        "size_increase_after_losses",
        "No position size increase after losses",
        size_after_loss_ok,
        size_after_loss_detail,
        observed=str(observed_risk),
        limit=str(limit_risk),
    )

    if cfg.forbid_martingale and trailing_losses >= 2:
        martingale_ok, martingale_detail, observed_risk, limit_risk = (
            _risk_normalized_comparison()
        )
    else:
        martingale_ok = True
        martingale_detail = "martingale guard does not apply"
        observed_risk = monetary_risk
        limit_risk = request.previous_trade_risk
    add(
        "no_martingale",
        "No martingale-style size escalation",
        martingale_ok,
        martingale_detail,
        observed=str(observed_risk),
        limit=str(limit_risk),
    )

    risk_for_limits = monetary_risk if monetary_risk is not None else ZERO
    daily_loss = max(ZERO, -request.realized_pnl_today)
    daily_limit = request.equity * cfg.max_daily_loss_pct / HUNDRED
    projected_daily = daily_loss + risk_for_limits
    daily_ok = daily_loss < daily_limit and projected_daily < daily_limit
    add(
        "daily_loss",
        "Daily loss limit is not breached by this trade",
        daily_ok,
        f"realized loss {daily_loss} + trade risk {risk_for_limits} = "
        f"{projected_daily} vs limit {daily_limit}",
        observed=str(projected_daily),
        limit=str(daily_limit),
    )

    weekly_loss = max(ZERO, -request.realized_pnl_week)
    weekly_limit = request.equity * cfg.max_weekly_loss_pct / HUNDRED
    projected_weekly = weekly_loss + risk_for_limits
    weekly_ok = weekly_loss < weekly_limit and projected_weekly < weekly_limit
    add(
        "weekly_loss",
        "Weekly loss limit is not breached by this trade",
        weekly_ok,
        f"realized loss {weekly_loss} + trade risk {risk_for_limits} = "
        f"{projected_weekly} vs limit {weekly_limit}",
        observed=str(projected_weekly),
        limit=str(weekly_limit),
    )

    peak_equity = (
        request.peak_equity
        if request.peak_equity is not None
        else max(request.equity, request.balance)
    )
    drawdown_pct = (
        (peak_equity - request.equity) / peak_equity * HUNDRED
        if peak_equity > ZERO
        else ZERO
    )
    add(
        "drawdown",
        "Drawdown is within the configured maximum",
        drawdown_pct < cfg.max_drawdown_pct,
        f"drawdown {drawdown_pct}% vs max {cfg.max_drawdown_pct}%",
        observed=str(drawdown_pct),
        limit=str(cfg.max_drawdown_pct),
    )

    leverage: Optional[Decimal] = None
    if request.spec.leverage is not None and request.spec.leverage > ONE:
        leverage = request.spec.leverage
    elif request.account_leverage is not None and request.account_leverage > ONE:
        leverage = request.account_leverage

    if leverage is None:
        margin_ok = True
        margin_detail = "instrument is not leveraged"
        liquidation_ok = True
        liquidation_detail = "instrument is not leveraged"
    else:
        required_margin = proposed_notional / leverage
        available_margin = (
            request.free_margin
            if request.free_margin is not None
            else request.equity
        )
        required_with_buffer = required_margin * (
            ONE + cfg.margin_buffer_pct / HUNDRED
        )
        margin_ok = available_margin >= required_with_buffer
        margin_detail = (
            f"required margin {required_with_buffer} (with buffer) vs available "
            f"{available_margin}"
        )

        if total_exposure > ZERO and risk_price is not None:
            liquidation_distance = (
                entry * request.equity / total_exposure
            )
            required_distance = (
                risk_price * cfg.min_liquidation_distance_multiple
            )
            liquidation_ok = liquidation_distance >= required_distance
            liquidation_detail = (
                f"liquidation distance {liquidation_distance} vs required "
                f"{required_distance}"
            )
        elif total_exposure <= ZERO:
            liquidation_ok = True
            liquidation_detail = "no exposure"
        else:
            liquidation_ok = False
            liquidation_detail = "stop distance unavailable for liquidation check"

    add(
        "margin",
        "Sufficient free margin for the proposed position",
        margin_ok,
        margin_detail,
        limit=str(cfg.margin_buffer_pct) + "% buffer",
    )
    add(
        "liquidation_distance",
        "Stop loss is hit before liquidation",
        liquidation_ok,
        liquidation_detail,
        limit=f"{cfg.min_liquidation_distance_multiple}x stop distance",
    )

    failed_checks = tuple(
        check
        for check in checks
        if not check.passed and check.severity is CheckSeverity.BLOCK
    )
    approved = not failed_checks
    limits = {
        "risk_per_trade_pct": str(cfg.risk_per_trade_pct),
        "max_daily_loss_pct": str(cfg.max_daily_loss_pct),
        "max_weekly_loss_pct": str(cfg.max_weekly_loss_pct),
        "max_concurrent_positions": str(cfg.max_concurrent_positions),
        "min_rr": str(cfg.min_rr),
        "max_total_exposure_pct": str(cfg.max_total_exposure_pct),
        "max_correlated_positions": str(cfg.max_correlated_positions),
        "max_drawdown_pct": str(cfg.max_drawdown_pct),
        "max_data_age_seconds": str(cfg.max_data_age_seconds),
        "max_consecutive_losses": str(cfg.max_consecutive_losses),
        "news_filter_enabled": str(cfg.news_filter_enabled).lower(),
        "news_window_minutes": str(cfg.news_window_minutes),
        "news_min_impact": cfg.news_min_impact,
        "trading_sessions": (
            ";".join(
                f"{window.start}-{window.end}"
                for window in cfg.trading_sessions
            )
            if cfg.trading_sessions
            else "24/7"
        ),
    }

    return RiskDecision(
        approved=approved,
        outcome=RiskOutcome.APPROVED if approved else RiskOutcome.REJECTED,
        symbol=request.symbol,
        side=request.side,
        config_hash=cfg.config_hash,
        input_hash=input_hash,
        final_volume=final_volume,
        raw_volume=raw_volume,
        monetary_risk=monetary_risk,
        risk_pct_of_equity=risk_pct_of_equity,
        gross_rr=gross_rr,
        effective_rr=effective_rr,
        effective_risk_price=effective_risk_price,
        effective_reward_price=effective_reward_price,
        costs=costs,
        exposure=exposure,
        checks=tuple(checks),
        failed_checks=failed_checks,
        reasons=tuple(
            f"{check.check_id}: {check.detail}" for check in failed_checks
        ),
        limits=limits,
    )


def decide(
    request: RiskRequest, config: Optional[RiskConfig] = None
) -> RiskDecision:
    return evaluate(request, config)
