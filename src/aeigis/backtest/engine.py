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

from bisect import bisect_right
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Callable, Optional

from aeigis.backtest.account import (
    Account as _Account,
    build_risk_request as _risk_request,
    close_trade as _close,
    mark_to_market as _mark_to_market,
    open_from_fill as _open_from_fill,
)
from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.execution import ExecutionModel
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.backtest.models import (
    BacktestResult,
    ClosedTrade,
    EquityPoint,
    OpenTrade,
    RejectedProposal,
)
from aeigis.backtest.proposals import TradeProposal, build_proposal
from aeigis.contracts.market import Candle
from aeigis.risk.engine import evaluate
from aeigis.smc.mtf import analyze
from aeigis.smc.tcr import within_trade_window
from aeigis.smc.utils import closed_candles

ZERO = Decimal("0")
ENGINE_VERSION = "aeigis-backtest-1.0"


def run_backtest(
    dataset: MarketDataset,
    config: Optional[BacktestConfig] = None,
    *,
    step: int = 1,
    warmup_bars: Optional[int] = None,
    analysis_bars: Optional[int] = None,
    progress: Optional[Callable[[int, int, datetime], None]] = None,
    progress_every: int = 50,
) -> BacktestResult:
    """Replay a dataset chronologically.

    ``step`` evaluates *new setups* every ``step`` M5 closes while still
    resolving stop/target exits on every close. ``warmup_bars`` trims each
    timeframe to a bounded history (M5 equivalent) before the run so
    ``analyze`` never scans the entire supplied history. ``analysis_bars``
    bounds the *trailing* history passed to each ``analyze`` call (M5
    equivalent, resolved per timeframe) so a long replay stays linear; the
    slice always ends at the current close, so no future candle is exposed.
    All knobs are deterministic. ``progress`` is called roughly every
    ``progress_every`` decision moments for long runs.
    """
    if step < 1:
        raise ValueError("step must be >= 1")
    if warmup_bars is not None and warmup_bars < 1:
        raise ValueError("warmup_bars must be >= 1")
    if analysis_bars is not None and analysis_bars < 1:
        raise ValueError("analysis_bars must be >= 1")
    if progress_every < 1:
        raise ValueError("progress_every must be >= 1")
    cfg = config or BacktestConfig()
    symbols: tuple[SymbolData, ...] = dataset.symbols
    if warmup_bars is not None:
        symbols = tuple(
            _trim_symbol(item, warmup_bars) for item in symbols
        )
        dataset = MarketDataset(symbols=symbols, dataset_ref=dataset.dataset_ref)
    by_symbol = {item.symbol: item for item in symbols}
    h4_closes = {
        item.symbol: [candle.close_time for candle in item.h4] for item in symbols
    }
    m15_closes = {
        item.symbol: [candle.close_time for candle in item.m15] for item in symbols
    }
    m5_closes = {
        item.symbol: [candle.close_time for candle in item.m5] for item in symbols
    }
    analysis_h4 = max(180, analysis_bars // 48) if analysis_bars else None
    analysis_m15 = max(400, analysis_bars // 3) if analysis_bars else None
    analysis_m5 = analysis_bars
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
    entered_setups: set[tuple[str, str]] = set()
    rejected: list[RejectedProposal] = []
    curve: list[EquityPoint] = []
    moments = sorted(events)
    total_moments = len(moments)

    for position, moment in enumerate(moments):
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

        # Phase 2: evaluate new setups at the same close. The stride skips
        # analysis-only work; open trades are still marked and exited above.
        if step > 1 and position % step:
            current_symbols = []
        for symbol in current_symbols:
            item = by_symbol[symbol]
            model = execs[symbol]
            candle = m5_by_close[(symbol, moment)]
            last_price[symbol] = candle.close

            if analysis_bars is None:
                h4_view, m15_view, m5_view = item.h4, item.m15, item.m5
            else:
                h4_end = bisect_right(h4_closes[symbol], moment)
                m15_end = bisect_right(m15_closes[symbol], moment)
                m5_end = bisect_right(m5_closes[symbol], moment)
                h4_view = item.h4[max(0, h4_end - analysis_h4) : h4_end]
                m15_view = item.m15[max(0, m15_end - analysis_m15) : m15_end]
                m5_view = item.m5[max(0, m5_end - analysis_m5) : m5_end]

            if not closed_candles(h4_view, moment):
                continue
            if not closed_candles(m15_view, moment):
                continue
            if not closed_candles(m5_view, moment):
                continue
            if cfg.smc.require_trade_window:
                allowed, _reason = within_trade_window(moment, cfg.smc)
                if not allowed:
                    continue

            # One idea, one position: never stack a second entry on a symbol
            # while an existing position there is still open. Without this the
            # engine re-detects the same structural break on adjacent M5 closes
            # (a new setup id each time) and opens up to
            # ``max_concurrent_positions`` copies of one trade, multiplying risk
            # far past the per-trade budget.
            if open_trades[symbol]:
                continue

            spread_ok = (
                True
                if cfg.execution.max_spread is None
                else model.spread <= cfg.execution.max_spread
            )
            try:
                bundle = analyze(
                    symbol,
                    h4_view,
                    m15_view,
                    m5_view,
                    cfg.smc,
                    as_of=moment,
                    spread_ok=spread_ok,
                )
            except ValueError:
                continue

            proposal = build_proposal(
                bundle,
                closed_candles(m5_view, moment),
                cfg,
                venue=item.venue,
            )
            setup = bundle.setup
            confirmation = bundle.confirmation
            if (
                setup is not None
                and setup.valid
                and confirmation is not None
                and confirmation.entry_confirmed
            ):
                key = (symbol, setup.setup_id)
                if key in entered_setups:
                    continue
                # Reserve the setup on its first confirmed bar. A later
                # proposal for the same setup_id can never open a second trade,
                # even if the confirmation stays true for many M5 closes.
                entered_setups.add(key)
            if proposal is None:
                continue
            entered_setups.add((symbol, proposal.setup_id))

            equity_before = _mark_to_market(
                account.balance, open_trades, last_price, execs, moment=moment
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

        equity = _mark_to_market(
            account.balance, open_trades, last_price, execs, moment=moment
        )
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
        if progress is not None and (
            (position + 1) % progress_every == 0
            or position + 1 == total_moments
        ):
            progress(position + 1, total_moments, moment)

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


def _trim_symbol(item: SymbolData, warmup_bars: int) -> SymbolData:
    """Bound a symbol's history to a stable M5-equivalent prefix length."""
    h4_count = max(1, warmup_bars // 48)
    m15_count = max(1, warmup_bars // 3)
    return SymbolData(
        symbol=item.symbol,
        venue=item.venue,
        spec=item.spec,
        h4=item.h4[-h4_count:],
        m15=item.m15[-m15_count:],
        m5=item.m5[-warmup_bars:],
        spread=item.spread,
        commission_per_lot=item.commission_per_lot,
    )


def bundle_engine_version() -> str:
    from aeigis.smc.mtf import ENGINE_VERSION as SMC_ENGINE_VERSION

    return SMC_ENGINE_VERSION
