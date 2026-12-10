"""Chronological, closed-candle backtesting engine (Phase 5).

The loop advances one M5 close at a time. At each step it:

1. resolves stop-loss / take-profit exits for every symbol whose candle closed;
2. runs the *production* Phase 3 multi-timeframe coordinator (H4/M15/M5) with
   ``as_of=<candle close>`` so its closed-candle gate is the only source of
   decisions;
3. maps a valid, confirmed setup to a proposal;
4. sends the proposal to the *production* Phase 4 risk engine;
5. simulates an execution only when the risk decision is approved.

No SMC or risk logic is duplicated here. The engine only supplies explicit
inputs and models account equity, balance and fills.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Optional

from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.execution import ExecutionModel
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.backtest.models import (
    BacktestResult,
    ClosedTrade,
    EquityPoint,
    Fill,
    OpenTrade,
    RejectedProposal,
)
from aeigis.backtest.proposals import TradeProposal, build_proposal
from aeigis.backtest.regime import tag_session
from aeigis.contracts.enums import Side
from aeigis.contracts.account import Position
from aeigis.contracts.market import Candle
from aeigis.risk.engine import evaluate
from aeigis.risk.models import RiskDecision, RiskRequest, TradeOutcome
from aeigis.smc.mtf import analyze
from aeigis.smc.utils import closed_candles

ZERO = Decimal("0")
ENGINE_VERSION = "aeigis-backtest-1.0"


def _unrealized(
    trade: OpenTrade, price: Decimal, model: ExecutionModel
) -> Decimal:
    direction = Decimal("1") if trade.side is Side.LONG else Decimal("-1")
    return (price - trade.entry_price) * direction * trade.volume * model.price_value


def _monetary_risk(trade: OpenTrade, model: ExecutionModel) -> Decimal:
    """Loss if the stop is filled (includes spread, slippage and both commissions)."""
    if trade.side is Side.LONG:
        stop_fill = trade.stop_loss - model.half_spread - model.slippage
        risk_price = trade.entry_price - stop_fill
    else:
        stop_fill = trade.stop_loss + model.half_spread + model.slippage
        risk_price = stop_fill - trade.entry_price
    commission = trade.entry_commission + model.commission_per_lot * trade.volume
    return risk_price * trade.volume * model.price_value + commission


class _Account:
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


def _mark_to_market(
    balance: Decimal,
    open_trades: dict[str, list[OpenTrade]],
    last_price: dict[str, Decimal],
    execs: dict[str, ExecutionModel],
) -> Decimal:
    equity = balance
    for symbol in sorted(open_trades):
        price = last_price.get(symbol)
        if price is None:
            continue
        model = execs[symbol]
        for trade in open_trades[symbol]:
            equity += _unrealized(trade, price, model)
    return equity


def _position(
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
        unrealized_pnl=_unrealized(trade, mark, model),
    )


def _risk_request(
    *,
    proposal: TradeProposal,
    account: _Account,
    open_trades: dict[str, list[OpenTrade]],
    last_price: dict[str, Decimal],
    execs: dict[str, ExecutionModel],
    config: BacktestConfig,
    moment: datetime,
) -> RiskRequest:
    model = execs[proposal.symbol]
    equity = _mark_to_market(account.balance, open_trades, last_price, execs)
    equity = max(equity, Decimal("0.00000001"))
    positions: list[Position] = []
    exposure = ZERO
    for symbol in sorted(open_trades):
        mark = last_price[symbol]
        symbol_model = execs[symbol]
        for trade in open_trades[symbol]:
            positions.append(_position(trade, mark, symbol_model))
            exposure += (
                trade.volume * symbol_model.spec.contract_size * mark
            )
    previous_volume = account.closed[-1].volume if account.closed else None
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
        existing_exposure=exposure,
        spread=model.spread,
        commission_per_lot=model.commission_per_lot,
        slippage_per_side=model.slippage,
        session_time=moment,
        market_data_time=moment,
        data_complete=True,
        kill_switch=config.kill_switch,
    )


def _close(
    trade: OpenTrade,
    *,
    exit_price: Decimal,
    raw_exit_price: Decimal,
    exit_time: datetime,
    exit_reason: str,
    gap_fill: bool,
    model: ExecutionModel,
    account: _Account,
) -> ClosedTrade:
    exit_commission = model.commission_per_lot * trade.volume
    gross = model.gross_pnl(trade, exit_price)
    net = gross - trade.entry_commission - exit_commission
    account.balance += gross - exit_commission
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
        stop_loss=trade.stop_loss,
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
    )
    account.closed.append(closed)
    return closed


def _open_from_fill(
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
    )
    trade.risk_amount = _monetary_risk(trade, model)
    return trade


def run_backtest(
    dataset: MarketDataset, config: Optional[BacktestConfig] = None
) -> BacktestResult:
    cfg = config or BacktestConfig()
    symbols: tuple[SymbolData, ...] = dataset.symbols
    by_symbol = {item.symbol: item for item in symbols}
    execs = {
        item.symbol: ExecutionModel(
            item.spec,
            cfg.execution,
            spread=item.spread,
            commission_per_lot=item.commission_per_lot,
        )
        for item in symbols
    }

    m5_by_close: dict[tuple[str, datetime], Candle] = {}
    events: dict[datetime, list[str]] = defaultdict(list)
    for item in symbols:
        for candle in item.m5:
            m5_by_close[(item.symbol, candle.close_time)] = candle
            events[candle.close_time].append(item.symbol)

    account = _Account(cfg.initial_balance)
    open_trades: dict[str, list[OpenTrade]] = {item.symbol: [] for item in symbols}
    last_price: dict[str, Decimal] = {}
    seen: set[tuple[str, str]] = set()
    rejected: list[RejectedProposal] = []
    curve: list[EquityPoint] = []

    for moment in sorted(events):
        current_symbols = sorted(events[moment])

        # Phase 1: resolve exits using the candle that just closed.
        for symbol in current_symbols:
            candle = m5_by_close[(symbol, moment)]
            last_price[symbol] = candle.close
            model = execs[symbol]
            remaining: list[OpenTrade] = []
            for trade in open_trades[symbol]:
                resolution = model.resolve_exit(trade, candle)
                if resolution is None:
                    remaining.append(trade)
                    continue
                _close(
                    trade,
                    exit_price=resolution.price,
                    raw_exit_price=resolution.raw_price,
                    exit_time=resolution.time,
                    exit_reason=resolution.reason,
                    gap_fill=resolution.gap_fill,
                    model=model,
                    account=account,
                )
            open_trades[symbol] = remaining

        # Phase 2: evaluate new setups at the same close.
        for symbol in current_symbols:
            item = by_symbol[symbol]
            model = execs[symbol]
            candle = m5_by_close[(symbol, moment)]
            last_price[symbol] = candle.close

            if not closed_candles(item.h4, moment):
                continue
            if not closed_candles(item.m15, moment):
                continue
            if not closed_candles(item.m5, moment):
                continue

            spread_ok = (
                True
                if cfg.execution.max_spread is None
                else model.spread <= cfg.execution.max_spread
            )
            try:
                bundle = analyze(
                    symbol,
                    item.h4,
                    item.m15,
                    item.m5,
                    cfg.smc,
                    as_of=moment,
                    spread_ok=spread_ok,
                )
            except ValueError:
                continue

            proposal = build_proposal(
                bundle,
                closed_candles(item.m5, moment),
                cfg,
                venue=item.venue,
            )
            if proposal is None:
                continue
            key = (symbol, proposal.setup_id)
            if key in seen:
                continue
            seen.add(key)

            equity_before = _mark_to_market(
                account.balance, open_trades, last_price, execs
            )
            if equity_before <= ZERO:
                continue
            request = _risk_request(
                proposal=proposal,
                account=account,
                open_trades=open_trades,
                last_price=last_price,
                execs=execs,
                config=cfg,
                moment=moment,
            )
            decision = evaluate(request, cfg.risk)
            if not decision.approved:
                rejected.append(
                    RejectedProposal(
                        proposal_id=proposal.proposal_id,
                        symbol=proposal.symbol,
                        side=proposal.side,
                        setup_timeframe=proposal.setup_timeframe,
                        time=moment,
                        entry_price=proposal.entry_price,
                        stop_loss=proposal.stop_loss,
                        take_profit=proposal.take_profit,
                        requested_volume=decision.final_volume,
                        reasons=decision.reasons,
                        failed_checks=tuple(
                            check.check_id for check in decision.failed_checks
                        ),
                    )
                )
                continue

            approved_volume = decision.final_volume
            if approved_volume is None:
                continue
            fill_volume = model.executable_volume(approved_volume)
            if fill_volume <= ZERO:
                continue

            fill = model.entry_fill(
                proposal.entry_price,
                proposal.side,
                fill_volume,
                moment,
            )
            account.balance -= fill.commission
            trade = _open_from_fill(
                proposal,
                fill,
                decision=decision,
                equity_at_entry=equity_before,
                model=model,
                moment=moment,
            )
            open_trades[symbol].append(trade)

        equity = _mark_to_market(account.balance, open_trades, last_price, execs)
        account.peak_equity = max(account.peak_equity, equity)
        drawdown = (
            float((account.peak_equity - equity) / account.peak_equity * Decimal("100"))
            if account.peak_equity > ZERO
            else 0.0
        )
        realized = sum((trade.net_pnl for trade in account.closed), ZERO)
        curve.append(
            EquityPoint(
                time=moment,
                balance=account.balance,
                equity=equity,
                open_positions=sum(len(items) for items in open_trades.values()),
                realized_pnl=realized,
                drawdown_pct=drawdown,
            )
        )

    # Conservative end-of-data liquidation so every initiated trade is realised.
    end = dataset.data_end
    for symbol in sorted(open_trades):
        model = execs[symbol]
        for trade in open_trades[symbol]:
            resolution = model.forced_exit(
                trade, raw_price=last_price[symbol], time=end
            )
            _close(
                trade,
                exit_price=resolution.price,
                raw_exit_price=resolution.raw_price,
                exit_time=resolution.time,
                exit_reason=resolution.reason,
                gap_fill=resolution.gap_fill,
                model=model,
                account=account,
            )
        open_trades[symbol] = []
    final_equity = account.balance
    account.peak_equity = max(account.peak_equity, final_equity)
    realized = sum((trade.net_pnl for trade in account.closed), ZERO)
    curve.append(
        EquityPoint(
            time=end,
            balance=account.balance,
            equity=final_equity,
            open_positions=0,
            realized_pnl=realized,
            drawdown_pct=(
                float(
                    (account.peak_equity - final_equity)
                    / account.peak_equity
                    * Decimal("100")
                )
                if account.peak_equity > ZERO
                else 0.0
            ),
        )
    )

    return BacktestResult(
        initial_balance=cfg.initial_balance,
        final_balance=account.balance,
        final_equity=final_equity,
        config_hash=cfg.config_hash,
        dataset_ref=dataset.dataset_ref,
        data_start=dataset.data_start,
        data_end=dataset.data_end,
        trades=tuple(account.closed),
        rejected=tuple(rejected),
        equity_curve=tuple(curve),
        metadata={
            "engine_version": ENGINE_VERSION,
            "smc_engine_version": bundle_engine_version(),
            "smc_config_hash": cfg.smc_config_hash,
            "risk_config_hash": cfg.risk_config_hash,
            "symbols": tuple(item.symbol for item in symbols),
        },
    )


def bundle_engine_version() -> str:
    from aeigis.smc.mtf import ENGINE_VERSION as SMC_ENGINE_VERSION

    return SMC_ENGINE_VERSION
