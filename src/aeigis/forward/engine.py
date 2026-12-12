"""Deterministic paper-trading core for Phase 7.

The engine is a pure function of an ordered candle sequence and a frozen
``BacktestConfig``: it never reads the wall clock, never uses randomness and
never talks to a venue. It runs the *production* pipeline exactly as the Phase 5
backtester does:

    smc.mtf.analyze -> backtest.proposals.build_proposal -> risk.engine.evaluate

and simulates fills with the *same* ``ExecutionModel`` and shared account
helpers as the backtester, so SL/TP resolution, spread, slippage, commission,
equity and R multiples cannot drift between the two paths. No real order can be
placed from this module.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Iterable, Optional, Sequence

from aeigis.backtest.account import (
    Account,
    build_risk_request,
    close_trade,
    mark_to_market,
    open_from_fill,
)
from aeigis.approval.proposals import record_trade_proposal
from aeigis.approval.service import TradeApprovalService
from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.execution import ExecutionModel
from aeigis.backtest.market import MarketDataset
from aeigis.backtest.models import ClosedTrade, EquityPoint, OpenTrade
from aeigis.backtest.proposals import TradeProposal, build_proposal
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec
from aeigis.forward.models import (
    DecisionRecord,
    EvaluationRecord,
    ForwardResult,
    MissedRecord,
    PerformanceSnapshot,
    SignalRecord,
)
from aeigis.modes.models import OperatingMode
from aeigis.risk.engine import evaluate
from aeigis.risk.models import RiskDecision
from aeigis.smc.models import AnalysisBundle
from aeigis.smc.mtf import analyze
from aeigis.smc.utils import closed_candles

ZERO = Decimal("0")
ENGINE_VERSION = "aeigis-forward-paper-1.0"


@dataclass(frozen=True)
class ForwardSymbol:
    """Everything the paper engine needs to simulate one instrument."""

    symbol: str
    venue: Venue
    spec: SymbolSpec
    spread: Optional[Decimal] = None
    commission_per_lot: Optional[Decimal] = None

    @classmethod
    def from_dataset(cls, dataset: MarketDataset) -> tuple["ForwardSymbol", ...]:
        return tuple(
            cls(
                symbol=item.symbol,
                venue=item.venue,
                spec=item.spec,
                spread=item.spread,
                commission_per_lot=item.commission_per_lot,
            )
            for item in dataset.symbols
        )


class _Runtime:
    def __init__(self, forward_symbol: ForwardSymbol, model: ExecutionModel) -> None:
        self.symbol = forward_symbol.symbol
        self.venue = forward_symbol.venue
        self.spec = forward_symbol.spec
        self.model = model
        self.series: dict[Timeframe, dict[datetime, Candle]] = {}
        self.open_trades: list[OpenTrade] = []
        self.last_price: Optional[Decimal] = None

    def ingest(self, candle: Candle) -> None:
        if not candle.is_closed:
            return
        bucket = self.series.setdefault(candle.timeframe, {})
        bucket[candle.open_time] = candle

    def candles(self, timeframe: Timeframe) -> tuple[Candle, ...]:
        bucket = self.series.get(timeframe, {})
        return tuple(bucket[key] for key in sorted(bucket))

    def candle_at(self, timeframe: Timeframe, close_time: datetime) -> Optional[Candle]:
        for candle in self.candles(timeframe):
            if candle.close_time == close_time:
                return candle
        return None


def _evaluation(
    bundle: AnalysisBundle,
    proposal: Optional[TradeProposal],
    moment: datetime,
) -> EvaluationRecord:
    setup = bundle.setup
    confirmation = bundle.confirmation
    reasons: tuple[str, ...] = ()
    if confirmation is not None:
        reasons = tuple(confirmation.reasons)
    elif setup is not None:
        reasons = tuple(setup.reasons)
    return EvaluationRecord(
        as_of=moment,
        symbol=bundle.symbol,
        bias=bundle.bias.bias.value,
        trend=bundle.structure.trend.value,
        setup_id=setup.setup_id if setup is not None else None,
        setup_valid=setup.valid if setup is not None else None,
        entry_confirmed=bool(
            confirmation.entry_confirmed if confirmation is not None else False
        ),
        reached_zone=bool(
            confirmation.reached_zone if confirmation is not None else False
        ),
        rejection_ok=bool(
            confirmation.rejection_ok if confirmation is not None else False
        ),
        spread_ok=(
            confirmation.spread_ok if confirmation is not None else None
        ),
        volatility_ok=(
            confirmation.volatility_ok if confirmation is not None else None
        ),
        reasons=reasons,
        proposal_id=proposal.proposal_id if proposal is not None else None,
    )


def _signal(
    session_id: str,
    bundle: AnalysisBundle,
    proposal: TradeProposal,
    config: BacktestConfig,
) -> SignalRecord:
    setup = bundle.setup
    assert setup is not None  # build_proposal guarantees this
    return SignalRecord(
        signal_id=f"{session_id}:{bundle.symbol}:{proposal.setup_id}",
        as_of=proposal.created_at,
        symbol=proposal.symbol,
        venue=proposal.venue,
        side=proposal.side,
        setup_id=proposal.setup_id,
        setup_timeframe=proposal.setup_timeframe,
        direction=setup.direction.value,
        bias=bundle.bias.bias.value,
        entry_price=proposal.entry_price,
        stop_loss=proposal.stop_loss,
        take_profit=proposal.take_profit,
        ob_low=setup.ob_low,
        ob_high=setup.ob_high,
        reward_multiple=config.execution.reward_multiple,
        rationale=proposal.rationale,
        proposal_id=proposal.proposal_id,
    )


def _decision(
    session_id: str,
    decision: RiskDecision,
    proposal: TradeProposal,
    moment: datetime,
) -> DecisionRecord:
    return DecisionRecord(
        decision_id=f"{session_id}:{proposal.proposal_id}",
        as_of=moment,
        symbol=proposal.symbol,
        side=proposal.side,
        proposal_id=proposal.proposal_id,
        approved=decision.approved,
        outcome=decision.outcome.value,
        final_volume=decision.final_volume,
        monetary_risk=decision.monetary_risk,
        effective_rr=decision.effective_rr,
        failed_checks=tuple(check.check_id for check in decision.failed_checks),
        reasons=tuple(decision.reasons),
        checks=tuple(
            {
                "check_id": check.check_id,
                "name": check.name,
                "passed": check.passed,
                "detail": check.detail,
                "observed": check.observed,
                "limit": check.limit,
            }
            for check in decision.checks
        ),
        total_cost=decision.costs.total_cost,
        input_hash=decision.input_hash,
        config_hash=decision.config_hash,
    )


class PaperEngine:
    """Incremental, deterministic paper-trading state machine."""

    def __init__(
        self,
        config: BacktestConfig,
        symbols: Sequence[ForwardSymbol],
        *,
        session_id: Optional[str] = None,
        log: Optional[object] = None,
        approval_service: Optional[TradeApprovalService] = None,
        approval_mode: OperatingMode = OperatingMode.PAPER,
    ) -> None:
        if not symbols:
            raise ValueError("a paper engine needs at least one symbol")
        self.config = config
        self.session_id = session_id or f"paper:{config.config_hash[:16]}"
        self.log = log
        self._approvals = approval_service
        self._approval_mode = approval_mode
        self.execs: dict[str, ExecutionModel] = {}
        self.runtimes: dict[str, _Runtime] = {}
        for item in sorted(symbols, key=lambda value: value.symbol):
            if item.symbol in self.runtimes:
                raise ValueError(f"duplicate symbol {item.symbol!r}")
            model = ExecutionModel(
                item.spec,
                config.execution,
                spread=item.spread,
                commission_per_lot=item.commission_per_lot,
            )
            self.execs[item.symbol] = model
            self.runtimes[item.symbol] = _Runtime(item, model)
        self.account = Account(config.initial_balance)
        self.seen: set[tuple[str, str]] = set()
        self.unmapped: set[tuple[str, str]] = set()
        self.processed: set[datetime] = set()
        self._last_processed: Optional[datetime] = None
        self.signals: list[SignalRecord] = []
        self.decisions: list[DecisionRecord] = []
        self.missed: list[MissedRecord] = []
        self.evaluations: list[EvaluationRecord] = []
        self.equity_curve: list[EquityPoint] = []
        self.signals_by_proposal: dict[str, SignalRecord] = {}
        self.decisions_by_proposal: dict[str, DecisionRecord] = {}

    # --------------------------------------------------------------- ingestion
    @property
    def entry_timeframe(self) -> Timeframe:
        return self.config.smc.entry_timeframe

    def ingest(self, candles: Iterable[Candle]) -> None:
        for candle in candles:
            runtime = self.runtimes.get(candle.symbol)
            if runtime is None:
                raise ValueError(
                    f"candle for unknown symbol {candle.symbol!r}"
                )
            runtime.ingest(candle)

    def ingest_candles(self, candles: Iterable[Candle]) -> None:
        self.ingest(candles)

    def pending_entry_times(self) -> tuple[datetime, ...]:
        times = {
            candle.close_time
            for runtime in self.runtimes.values()
            for candle in runtime.candles(self.entry_timeframe)
            if candle.close_time not in self.processed
        }
        return tuple(sorted(times))

    # ------------------------------------------------------------------- loop
    def advance(self, *, finalize: bool = False, end: Optional[datetime] = None) -> None:
        for moment in self.pending_entry_times():
            if self._last_processed is not None and moment <= self._last_processed:
                self.processed.add(moment)
                continue
            self._step(moment)
            self.processed.add(moment)
            self._last_processed = moment
        if finalize:
            self.finalize(end)

    def _current_symbols(self, moment: datetime) -> list[str]:
        return [
            symbol
            for symbol in sorted(self.runtimes)
            if self.runtimes[symbol].candle_at(self.entry_timeframe, moment)
            is not None
        ]

    def _step(self, moment: datetime) -> None:
        current = self._current_symbols(moment)
        if not current:
            return

        # Phase 1: resolve exits with the entry-timeframe candle that just closed.
        for symbol in current:
            runtime = self.runtimes[symbol]
            candle = runtime.candle_at(self.entry_timeframe, moment)
            assert candle is not None
            runtime.last_price = candle.close
            remaining: list[OpenTrade] = []
            for trade in runtime.open_trades:
                resolution = runtime.model.resolve_exit(trade, candle)
                if resolution is None:
                    remaining.append(trade)
                    continue
                closed = close_trade(
                    trade,
                    exit_price=resolution.price,
                    raw_exit_price=resolution.raw_price,
                    exit_time=resolution.time,
                    exit_reason=resolution.reason,
                    gap_fill=resolution.gap_fill,
                    model=runtime.model,
                    account=self.account,
                )
                if self.log is not None:
                    self.log.record_exit(self.session_id, closed)
            runtime.open_trades = remaining

        # Phase 2: run the production pipeline at the same close.
        for symbol in current:
            self._evaluate(symbol, moment)

        self._append_equity(moment)

    # -------------------------------------------------------------- decisions
    def _evaluate(self, symbol: str, moment: datetime) -> None:
        runtime = self.runtimes[symbol]
        cfg = self.config
        bias_tf = cfg.smc.bias_timeframe
        setup_tf = cfg.smc.setup_timeframe
        entry_tf = cfg.smc.entry_timeframe
        h4 = runtime.candles(bias_tf)
        m15 = runtime.candles(setup_tf)
        m5 = runtime.candles(entry_tf)
        if not closed_candles(h4, moment):
            return
        if not closed_candles(m15, moment):
            return
        if not closed_candles(m5, moment):
            return

        spread_ok = (
            True
            if cfg.execution.max_spread is None
            else runtime.model.spread <= cfg.execution.max_spread
        )
        try:
            bundle = analyze(
                symbol,
                h4,
                m15,
                m5,
                cfg.smc,
                as_of=moment,
                spread_ok=spread_ok,
            )
        except ValueError:
            return

        closed_m5 = closed_candles(m5, moment)
        proposal = build_proposal(bundle, closed_m5, cfg, venue=runtime.venue)
        evaluation = _evaluation(bundle, proposal, moment)
        self.evaluations.append(evaluation)
        if self.log is not None:
            self.log.record_evaluation(self.session_id, evaluation)

        if proposal is None:
            setup = bundle.setup
            confirmation = bundle.confirmation
            if (
                setup is not None
                and confirmation is not None
                and confirmation.entry_confirmed
            ):
                unmapped_key = (symbol, setup.setup_id)
                if (
                    unmapped_key not in self.seen
                    and unmapped_key not in self.unmapped
                ):
                    self.unmapped.add(unmapped_key)
                    self._miss(
                        moment,
                        symbol,
                        reason_code="NO_PROPOSAL",
                        detail=(
                            "confirmed setup could not be mapped to valid "
                            "entry/stop/target levels"
                        ),
                        setup_id=setup.setup_id,
                    )
            return

        key = (symbol, proposal.setup_id)
        if key in self.seen:
            return
        self.seen.add(key)

        signal = _signal(self.session_id, bundle, proposal, cfg)
        self.signals.append(signal)
        self.signals_by_proposal[proposal.proposal_id] = signal
        if self.log is not None:
            self.log.record_signal(self.session_id, signal)

        equity_before = mark_to_market(
            self.account.balance,
            self._open_by_symbol(),
            self._last_prices(),
            self.execs,
            moment=moment,
        )
        if equity_before <= ZERO:
            self._miss(
                moment,
                symbol,
                reason_code="NO_EQUITY",
                detail="account equity exhausted before sizing",
                setup_id=proposal.setup_id,
                proposal=proposal,
                signal=signal,
            )
            return

        request = build_risk_request(
            proposal=proposal,
            account=self.account,
            open_trades=self._open_by_symbol(),
            last_price=self._last_prices(),
            execs=self.execs,
            config=cfg,
            moment=moment,
        )
        risk_decision = evaluate(request, cfg.risk)
        decision = _decision(self.session_id, risk_decision, proposal, moment)
        self.decisions.append(decision)
        self.decisions_by_proposal[proposal.proposal_id] = decision
        if self.log is not None:
            self.log.record_decision(self.session_id, decision, signal.signal_id)

        if not risk_decision.approved:
            detail = "; ".join(decision.reasons) or ", ".join(
                decision.failed_checks
            )
            self._miss(
                moment,
                symbol,
                reason_code="REJECTED_BY_RISK",
                detail=detail or "risk engine rejected the proposal",
                setup_id=proposal.setup_id,
                proposal=proposal,
                signal=signal,
                decision=decision,
            )
            return

        if self._approvals is not None:
            record_trade_proposal(
                self._approvals,
                proposal,
                risk_decision,
                mode=self._approval_mode,
                occurred_at=moment,
                submitted_by="forward-paper",
                data_reference=(
                    f"forward:{self.session_id}:{proposal.setup_id}"
                ),
                strategy_version=ENGINE_VERSION,
                config_hash=self.config.config_hash,
            )

        approved_volume = risk_decision.final_volume
        if approved_volume is None:
            self._miss(
                moment,
                symbol,
                reason_code="ZERO_VOLUME",
                detail="risk engine returned no final volume",
                setup_id=proposal.setup_id,
                proposal=proposal,
                signal=signal,
                decision=decision,
            )
            return
        fill_volume = runtime.model.executable_volume(approved_volume)
        if fill_volume <= ZERO:
            self._miss(
                moment,
                symbol,
                reason_code="ZERO_VOLUME",
                detail="approved volume floors to zero after step/min checks",
                setup_id=proposal.setup_id,
                proposal=proposal,
                signal=signal,
                decision=decision,
            )
            return

        fill = runtime.model.entry_fill(
            proposal.entry_price,
            proposal.side,
            fill_volume,
            moment,
        )
        self.account.balance -= fill.commission
        trade = open_from_fill(
            proposal,
            fill,
            decision=risk_decision,
            equity_at_entry=equity_before,
            model=runtime.model,
            moment=moment,
        )
        runtime.open_trades.append(trade)
        if self.log is not None:
            self.log.record_entry(
                self.session_id,
                trade,
                signal_id=signal.signal_id,
                decision_id=decision.decision_id,
            )

    # ----------------------------------------------------------------- record
    def _miss(
        self,
        moment: datetime,
        symbol: str,
        *,
        reason_code: str,
        detail: str,
        setup_id: Optional[str] = None,
        proposal: Optional[TradeProposal] = None,
        signal: Optional[SignalRecord] = None,
        decision: Optional[DecisionRecord] = None,
    ) -> None:
        record = MissedRecord(
            as_of=moment,
            symbol=symbol,
            setup_id=setup_id,
            proposal_id=proposal.proposal_id if proposal is not None else None,
            decision_id=decision.decision_id if decision is not None else None,
            side=proposal.side if proposal is not None else None,
            entry_price=proposal.entry_price if proposal is not None else None,
            stop_loss=proposal.stop_loss if proposal is not None else None,
            take_profit=proposal.take_profit if proposal is not None else None,
            reason_code=reason_code,
            detail=detail,
        )
        self.missed.append(record)
        if self.log is not None:
            self.log.record_missed(self.session_id, record)

    def _open_by_symbol(self) -> dict[str, list[OpenTrade]]:
        return {
            symbol: runtime.open_trades
            for symbol, runtime in self.runtimes.items()
        }

    def _last_prices(self) -> dict[str, Decimal]:
        return {
            symbol: runtime.last_price
            for symbol, runtime in self.runtimes.items()
            if runtime.last_price is not None
        }

    def _append_equity(self, moment: datetime) -> None:
        equity = mark_to_market(
            self.account.balance,
            self._open_by_symbol(),
            self._last_prices(),
            self.execs,
            moment=moment,
        )
        self.account.peak_equity = max(self.account.peak_equity, equity)
        drawdown = (
            float(
                (self.account.peak_equity - equity)
                / self.account.peak_equity
                * Decimal("100")
            )
            if self.account.peak_equity > ZERO
            else 0.0
        )
        realized = sum((trade.net_pnl for trade in self.account.closed), ZERO)
        point = EquityPoint(
            time=moment,
            balance=self.account.balance,
            equity=equity,
            open_positions=sum(
                len(runtime.open_trades) for runtime in self.runtimes.values()
            ),
            realized_pnl=realized,
            drawdown_pct=drawdown,
        )
        self.equity_curve.append(point)
        if self.log is not None:
            self.log.record_equity(self.session_id, point)

    def finalize(self, end: Optional[datetime] = None) -> None:
        """Conservatively liquidate any remaining trade so it has an outcome."""
        if end is None:
            times = [
                candle.close_time
                for runtime in self.runtimes.values()
                for timeframe in runtime.series
                for candle in runtime.candles(timeframe)
            ]
            end = max(times) if times else None
        if end is None:
            return
        for symbol in sorted(self.runtimes):
            runtime = self.runtimes[symbol]
            if runtime.last_price is None:
                continue
            for trade in runtime.open_trades:
                resolution = runtime.model.forced_exit(
                    trade, raw_price=runtime.last_price, time=end
                )
                closed = close_trade(
                    trade,
                    exit_price=resolution.price,
                    raw_exit_price=resolution.raw_price,
                    exit_time=resolution.time,
                    exit_reason=resolution.reason,
                    gap_fill=resolution.gap_fill,
                    model=runtime.model,
                    account=self.account,
                )
                if self.log is not None:
                    self.log.record_exit(self.session_id, closed)
            runtime.open_trades = []
        final_equity = self.account.balance
        self.account.peak_equity = max(self.account.peak_equity, final_equity)
        realized = sum((trade.net_pnl for trade in self.account.closed), ZERO)
        point = EquityPoint(
            time=end,
            balance=self.account.balance,
            equity=final_equity,
            open_positions=0,
            realized_pnl=realized,
            drawdown_pct=(
                float(
                    (self.account.peak_equity - final_equity)
                    / self.account.peak_equity
                    * Decimal("100")
                )
                if self.account.peak_equity > ZERO
                else 0.0
            ),
        )
        # If the session's last step already recorded a point at ``end`` it was
        # captured *before* forced liquidation, so replace it with the final,
        # post-liquidation state. This keeps equity timestamps unique so the
        # engine curve and the SQLite ``forward_equity`` ledger stay identical.
        if self.equity_curve and self.equity_curve[-1].time == end:
            self.equity_curve[-1] = point
        else:
            self.equity_curve.append(point)
        if self.log is not None:
            self.log.record_equity(self.session_id, point)

    # -------------------------------------------------------------- reporting
    def snapshot(self) -> PerformanceSnapshot:
        from aeigis.backtest.metrics import compute_metrics

        stats = compute_metrics(
            self.account.closed,
            initial_balance=self.config.initial_balance,
            equity_curve=self.equity_curve or None,
        )
        if self.equity_curve:
            last = self.equity_curve[-1]
            equity = last.equity
            balance = last.balance
            as_of = last.time
            open_positions = last.open_positions
        else:
            equity = balance = self.account.balance
            as_of = None
            open_positions = sum(
                len(runtime.open_trades) for runtime in self.runtimes.values()
            )
        return PerformanceSnapshot(
            session_id=self.session_id,
            as_of=as_of,
            initial_balance=self.config.initial_balance,
            balance=balance,
            equity=equity,
            open_positions=open_positions,
            realized_pnl=stats.net_pnl,
            unrealized_pnl=equity - balance,
            total_trades=stats.total_trades,
            wins=stats.wins,
            losses=stats.losses,
            breakeven=stats.breakeven,
            win_rate=stats.win_rate,
            profit_factor=stats.profit_factor,
            net_pnl=stats.net_pnl,
            expectancy=stats.expectancy,
            avg_r=stats.avg_r,
            max_drawdown=stats.max_drawdown,
            max_drawdown_pct=stats.max_drawdown_pct,
            net_return_pct=stats.net_return_pct,
            total_costs=stats.total_costs,
        )

    def result(self) -> ForwardResult:
        times = [
            candle.close_time
            for runtime in self.runtimes.values()
            for timeframe in runtime.series
            for candle in runtime.candles(timeframe)
        ]
        opens = [
            candle.open_time
            for runtime in self.runtimes.values()
            for timeframe in runtime.series
            for candle in runtime.candles(timeframe)
        ]
        open_trades = tuple(
            trade
            for symbol in sorted(self.runtimes)
            for trade in self.runtimes[symbol].open_trades
        )
        return ForwardResult(
            session_id=self.session_id,
            config_hash=self.config.config_hash,
            data_start=min(opens) if opens else self.equity_curve[0].time,
            data_end=max(times) if times else self.equity_curve[-1].time,
            trades=tuple(self.account.closed),
            open_trades=open_trades,
            signals=tuple(self.signals),
            decisions=tuple(self.decisions),
            missed=tuple(self.missed),
            evaluations=tuple(self.evaluations),
            equity_curve=tuple(self.equity_curve),
            snapshot=self.snapshot(),
            metadata={
                "engine_version": ENGINE_VERSION,
                "mode": "PAPER",
                "smc_config_hash": self.config.smc_config_hash,
                "risk_config_hash": self.config.risk_config_hash,
                "symbols": tuple(sorted(self.runtimes)),
            },
        )


def run_paper_session(
    dataset: MarketDataset,
    config: Optional[BacktestConfig] = None,
    *,
    session_id: Optional[str] = None,
    log: Optional[object] = None,
    approval_service: Optional[TradeApprovalService] = None,
    approval_mode: OperatingMode = OperatingMode.PAPER,
) -> ForwardResult:
    """Replay a validated candle dataset through the deterministic paper engine.

    This is the function used both by recorded-data tests and by the live-poll
    wrapper (which feeds incrementally fetched closed candles instead). When an
    approval service is supplied, risk-approved proposals are also recorded as
    PENDING_APPROVAL for the human gate; paper fills are unchanged.
    """
    cfg = config or BacktestConfig()
    resolved_id = session_id or (
        f"paper:{dataset.dataset_ref}:{cfg.config_hash[:12]}:"
        f"{dataset.data_start.isoformat()}"
    )
    symbols = ForwardSymbol.from_dataset(dataset)
    engine = PaperEngine(
        cfg,
        symbols,
        session_id=resolved_id,
        log=log,
        approval_service=approval_service,
        approval_mode=approval_mode,
    )
    if log is not None:
        log.start_session(
            session_id=resolved_id,
            mode="PAPER",
            config=cfg,
            symbols=tuple(item.symbol for item in symbols),
            data_start=dataset.data_start,
            data_end=dataset.data_end,
            created_at=dataset.data_start,
        )
    for item in dataset.symbols:
        engine.ingest((*item.h4, *item.m15, *item.m5))
    engine.advance(finalize=True, end=dataset.data_end)
    if log is not None:
        log.finish_session(resolved_id, data_end=dataset.data_end)
    return engine.result()
