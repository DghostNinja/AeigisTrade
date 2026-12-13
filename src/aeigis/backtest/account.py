"""Reusable paper-account mechanics shared by the backtester and forward tester.

This module is the single source of truth for how an approved proposal becomes
an open trade, how open trades are marked to market, how a risk request is
assembled, and how a trade is closed and accounted. Both the Phase 5 backtester
and the Phase 7 paper engine call exactly these helpers so simulated fills,
costs, equity and P&L can never drift between the two paths.

No SMC or risk *logic* lives here: the helpers only marshal explicit inputs and
invoke the production ``risk.evaluate`` / ``ExecutionModel`` at the call site.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional

from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.execution import ExecutionModel
from aeigis.backtest.models import ClosedTrade, Fill, OpenTrade
from aeigis.backtest.proposals import TradeProposal
from aeigis.backtest.regime import tag_session
from aeigis.contracts.account import Position
from aeigis.contracts.enums import Side
from aeigis.risk.models import RiskDecision, RiskRequest, TradeOutcome

ZERO = Decimal("0")


def unrealized(trade: OpenTrade, price: Decimal, model: ExecutionModel) -> Decimal:
    direction = Decimal("1") if trade.side is Side.LONG else Decimal("-1")
    return (
        (price - trade.entry_price)
        * direction
        * trade.volume
        * model.price_value
    )


def monetary_risk(trade: OpenTrade, model: ExecutionModel) -> Decimal:
    """Loss if the stop is filled (includes spread, slippage and both commissions)."""
    if trade.side is Side.LONG:
        stop_fill = trade.stop_loss - model.half_spread - model.slippage
        risk_price = trade.entry_price - stop_fill
    else:
        stop_fill = trade.stop_loss + model.half_spread + model.slippage
        risk_price = stop_fill - trade.entry_price
    commission = trade.entry_commission + model.commission_per_lot * trade.volume
    return risk_price * trade.volume * model.price_value + commission


class Account:
    """Cash balance, peak equity and closed-trade ledger for one session."""

    def __init__(self, initial_balance: Decimal) -> None:
        self.balance = initial_balance
        self.peak_equity = initial_balance
        self.closed: list[ClosedTrade] = []

    def realized_today(self, moment: datetime) -> Decimal:
        return sum(
            (
                trade.net_pnl
                for trade in self.closed
                if trade.exit_time.date() == moment.date()
            ),
            ZERO,
        )

    def realized_week(self, moment: datetime) -> Decimal:
        year, week, _ = moment.isocalendar()
        return sum(
            (
                trade.net_pnl
                for trade in self.closed
                if trade.exit_time.isocalendar()[:2] == (year, week)
            ),
            ZERO,
        )

    def recent_outcomes(self) -> tuple[TradeOutcome, ...]:
        return tuple(
            TradeOutcome(
                won=trade.net_pnl > ZERO,
                pnl=trade.net_pnl,
                closed_at=trade.exit_time,
            )
            for trade in self.closed
        )


def mark_to_market(
    balance: Decimal,
    open_trades: dict[str, list[OpenTrade]],
    last_price: dict[str, Decimal],
    execs: dict[str, ExecutionModel],
    moment: Optional[datetime] = None,
) -> Decimal:
    equity = balance
    for symbol in sorted(open_trades):
        price = last_price.get(symbol)
        if price is None:
            continue
        model = execs[symbol]
        for trade in open_trades[symbol]:
            equity += unrealized(trade, price, model)
            if moment is not None:
                equity -= model.swap_cost(trade, moment)
    return equity


def position_from(
    trade: OpenTrade, mark: Decimal, model: ExecutionModel
) -> Position:
    return Position(
        position_id=trade.trade_id,
        symbol=trade.symbol,
        venue=trade.venue,
        side=trade.side,
        volume=trade.volume,
        entry_price=trade.entry_price,
        current_sl=trade.stop_loss,
        current_tp=trade.take_profit,
        open_time=trade.entry_time,
        unrealized_pnl=unrealized(trade, mark, model),
    )


def build_risk_request(
    *,
    proposal: TradeProposal,
    account: Account,
    open_trades: dict[str, list[OpenTrade]],
    last_price: dict[str, Decimal],
    execs: dict[str, ExecutionModel],
    config: BacktestConfig,
    moment: datetime,
) -> RiskRequest:
    model = execs[proposal.symbol]
    equity = mark_to_market(
        account.balance, open_trades, last_price, execs, moment=moment
    )
    equity = max(equity, Decimal("0.00000001"))
    positions: list[Position] = []
    exposure = ZERO
    for symbol in sorted(open_trades):
        trades = open_trades[symbol]
        if not trades:
            continue
        # A symbol can have open trades before its first mark is available when
        # multi-symbol series start at different times. Fall back to the trade's
        # own entry price so risk evaluation never crashes on a missing mark.
        mark = last_price.get(symbol)
        if mark is None:
            mark = trades[0].entry_price
        symbol_model = execs[symbol]
        for trade in trades:
            positions.append(position_from(trade, mark, symbol_model))
            exposure += (
                trade.volume * symbol_model.spec.contract_size * mark
            )
    previous_trade = account.closed[-1] if account.closed else None
    previous_volume = previous_trade.volume if previous_trade is not None else None
    previous_risk = (
        previous_trade.risk_amount if previous_trade is not None else None
    )
    previous_symbol = (
        previous_trade.symbol if previous_trade is not None else None
    )
    return RiskRequest(
        symbol=proposal.symbol,
        venue=proposal.venue,
        side=proposal.side,
        entry_price=proposal.entry_price,
        stop_loss=proposal.stop_loss,
        take_profit=proposal.take_profit,
        spec=model.spec,
        equity=equity,
        balance=max(account.balance, Decimal("0.00000001")),
        free_margin=equity,
        open_positions=tuple(positions),
        realized_pnl_today=account.realized_today(moment),
        realized_pnl_week=account.realized_week(moment),
        peak_equity=max(account.peak_equity, equity),
        recent_outcomes=account.recent_outcomes(),
        previous_trade_volume=previous_volume,
        previous_trade_risk=previous_risk,
        previous_trade_symbol=previous_symbol,
        existing_exposure=exposure,
        spread=model.spread,
        commission_per_lot=model.commission_per_lot,
        slippage_per_side=model.slippage,
        session_time=moment,
        market_data_time=moment,
        data_complete=True,
        kill_switch=config.kill_switch,
    )


def close_trade(
    trade: OpenTrade,
    *,
    exit_price: Decimal,
    raw_exit_price: Decimal,
    exit_time: datetime,
    exit_reason: str,
    gap_fill: bool,
    model: ExecutionModel,
    account: Account,
) -> ClosedTrade:
    exit_commission = model.commission_per_lot * trade.volume
    gross = model.gross_pnl(trade, exit_price)
    swap_cost = model.swap_cost(trade, exit_time)
    net = gross - trade.entry_commission - exit_commission - swap_cost
    account.balance += gross - exit_commission - swap_cost
    risk_amount = trade.risk_amount
    r_multiple = (
        float(net / risk_amount) if risk_amount > ZERO else None
    )
    closed = ClosedTrade(
        trade_id=trade.trade_id,
        proposal_id=trade.proposal_id,
        setup_id=trade.setup_id,
        symbol=trade.symbol,
        venue=trade.venue,
        side=trade.side,
        setup_timeframe=trade.setup_timeframe,
        volume=trade.volume,
        entry_price=trade.entry_price,
        raw_entry_price=trade.raw_entry_price,
        stop_loss=(
            trade.initial_stop_loss
            if trade.initial_stop_loss is not None
            else trade.stop_loss
        ),
        take_profit=trade.take_profit,
        entry_time=trade.entry_time,
        exit_time=exit_time,
        exit_price=exit_price,
        raw_exit_price=raw_exit_price,
        exit_reason=exit_reason,
        gap_fill=gap_fill,
        entry_commission=trade.entry_commission,
        exit_commission=exit_commission,
        gross_pnl=gross,
        net_pnl=net,
        risk_amount=risk_amount,
        r_multiple=r_multiple,
        equity_at_entry=trade.equity_at_entry,
        session=trade.session,
        regime=trade.regime,
        spread=trade.spread,
        slippage=trade.slippage,
        spread_slippage_cost=model.spread_slippage_cost(trade, exit_price),
        swap_cost=swap_cost,
    )
    account.closed.append(closed)
    return closed


def open_from_fill(
    proposal: TradeProposal,
    fill: Fill,
    *,
    decision: RiskDecision,
    equity_at_entry: Decimal,
    model: ExecutionModel,
    moment: datetime,
) -> OpenTrade:
    trade = OpenTrade(
        trade_id=f"{proposal.proposal_id}@{moment.isoformat()}",
        proposal_id=proposal.proposal_id,
        setup_id=proposal.setup_id,
        symbol=proposal.symbol,
        venue=proposal.venue,
        side=proposal.side,
        setup_timeframe=proposal.setup_timeframe,
        volume=fill.volume,
        entry_price=fill.price,
        raw_entry_price=proposal.entry_price,
        stop_loss=proposal.stop_loss,
        take_profit=proposal.take_profit,
        entry_time=fill.time,
        entry_commission=fill.commission,
        risk_amount=ZERO,
        equity_at_entry=equity_at_entry,
        session=tag_session(moment).value,
        regime=proposal.regime,
        spread=model.spread,
        slippage=model.slippage,
        initial_stop_loss=proposal.stop_loss,
    )
    trade.risk_amount = monetary_risk(trade, model)
    return trade
