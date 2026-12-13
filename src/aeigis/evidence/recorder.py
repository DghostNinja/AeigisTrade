"""Continuous forward PAPER evidence recorder.

Each cycle fetches recent *closed* H4/M15/M5 candles for every watchlist
symbol, advances any open paper trade through the newly closed bars, then runs
the production pipeline at the latest closed M5 bar:

    smc.mtf.analyze -> backtest.proposals.build_proposal -> risk.engine.evaluate

Approved proposals are filled with the same ``ExecutionModel`` and account
helpers as the backtester and paper engine. Every evaluation and every paper
trade is persisted to SQLite. No order is ever submitted; the venue adapter is
used for market data only.

The recorder is restart-safe: open trades and closed outcomes are reloaded from
the evidence database each cycle, so a process restart neither loses nor
duplicates a paper trade.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Callable, Optional, Sequence

from aeigis.adapters.errors import (
    AdapterError,
    AdapterAuthError,
    DataUnavailableError,
    RateLimitError,
    VenueRequestError,
)
from aeigis.backtest.account import (
    Account,
    build_risk_request,
    close_trade,
    mark_to_market,
    open_from_fill,
)
from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.execution import ExecutionModel
from aeigis.backtest.models import OpenTrade
from aeigis.backtest.proposals import build_proposal
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.timestamps import ensure_utc, now_utc
from aeigis.data.freshness import candle_fresh
from aeigis.evidence.models import (
    NO_TRADE,
    REJECTED,
    TRADE,
    Evaluation,
    SymbolResult,
)
from aeigis.evidence.store import (
    EvidenceStore,
    closed_trade_from_row,
    open_trade_from_row,
    spec_from_row,
)
from aeigis.forward.live import LiveDataConfig, fetch_symbol_data
from aeigis.risk.engine import evaluate
from aeigis.sessions.market_hours import (
    DEFAULT_MARKET_HOURS,
    MarketHoursConfig,
    market_status,
)
from aeigis.smc.mtf import analyze
from aeigis.smc.utils import closed_candles

ZERO = Decimal("0")
DEFAULT_INTERVAL_SECONDS = 300
DEFAULT_DB_PATH = "data/evidence.db"
DEFAULT_WATCHLIST = (
    "EUR/GBP",
    "GBP/USD",
    "USD/CAD",
    "BTC/USD",
    "XAU/USD",
)
H4_COUNT = 240
M15_COUNT = 400
M5_COUNT = 600
PAGE_SIZE = 1400
DEFAULT_PAPER_MIN_VOLUME = Decimal("0.01")
DEFAULT_FRESHNESS_TOLERANCE = 2.0


@dataclass
class _State:
    """In-memory portfolio rebuilt from SQLite at the start of each cycle."""

    account: Account
    execs: dict[str, ExecutionModel] = field(default_factory=dict)
    open_trades: dict[str, list[OpenTrade]] = field(default_factory=dict)
    last_prices: dict[str, Decimal] = field(default_factory=dict)
    open_meta: dict[tuple[str, str, str], dict[str, object]] = field(
        default_factory=dict
    )
    setup_keys: set[tuple[str, str, str]] = field(default_factory=set)


def _parse_dt(value: object) -> Optional[datetime]:
    if not value:
        return None
    return datetime.fromisoformat(str(value))


def _truncate(text: str, limit: int = 600) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _last_closed_close_time(candles, now: datetime) -> Optional[datetime]:
    closed = [
        candle
        for candle in candles
        if candle.is_closed and candle.close_time <= now
    ]
    if not closed:
        return None
    return max(closed, key=lambda candle: candle.open_time).close_time


class EvidenceRecorder:
    """Run the production paper pipeline on a schedule and accumulate evidence."""

    def __init__(
        self,
        adapter,
        *,
        db_path: str = DEFAULT_DB_PATH,
        store: Optional[EvidenceStore] = None,
        watchlist: Sequence[str] = DEFAULT_WATCHLIST,
        config: Optional[BacktestConfig] = None,
        preset: str = "tcr",
        interval: int = DEFAULT_INTERVAL_SECONDS,
        paper_min_volume: Optional[Decimal] = DEFAULT_PAPER_MIN_VOLUME,
        h4_count: int = H4_COUNT,
        m15_count: int = M15_COUNT,
        m5_count: int = M5_COUNT,
        page_size: int = PAGE_SIZE,
        freshness_tolerance: float = DEFAULT_FRESHNESS_TOLERANCE,
        ignore_market_gate: bool = False,
        market_hours: MarketHoursConfig = DEFAULT_MARKET_HOURS,
        logger: Optional[logging.Logger] = None,
        now_fn: Callable[[], datetime] = now_utc,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if interval <= 0:
            raise ValueError("interval must be > 0")
        if freshness_tolerance < 0:
            raise ValueError("freshness_tolerance must be >= 0")
        self.adapter = adapter
        name = str(preset).strip().lower()
        allowed = {"tcr", "tcr_tuned", "baseline", "legacy"}
        if name not in allowed:
            raise ValueError(f"preset must be one of {sorted(allowed)}")
        self.preset = name
        if config is not None:
            self.config = config
        elif name == "tcr":
            self.config = BacktestConfig.tcr()
        elif name in {"tcr_tuned", "baseline"}:
            from aeigis.risk.config import RiskConfig
            from aeigis.smc.config import SMCPresets

            smc = SMCPresets.tcr_tuned() if name == "tcr_tuned" else SMCPresets.baseline()
            self.config = BacktestConfig.tcr(
                smc=smc,
                risk=RiskConfig(
                    risk_per_trade_pct=Decimal("1.5"),
                    max_total_exposure_pct=Decimal("5000"),
                    max_daily_loss_pct=Decimal("5"),
                ),
            )
        else:
            self.config = BacktestConfig()
        self.interval = int(interval)
        self.paper_min_volume = (
            None if paper_min_volume is None else Decimal(str(paper_min_volume))
        )
        self.h4_count = int(h4_count)
        self.m15_count = int(m15_count)
        self.m5_count = int(m5_count)
        self.page_size = int(page_size)
        self.freshness_tolerance = float(freshness_tolerance)
        self.ignore_market_gate = bool(ignore_market_gate)
        self.market_hours = market_hours
        self.watchlist = tuple(dict.fromkeys(str(item).strip() for item in watchlist if str(item).strip()))
        self.store = store or EvidenceStore(db_path)
        self._owns_store = store is None
        self._logger = logger or logging.getLogger(__name__)
        self._now = now_fn
        self._sleep = sleep

    # ------------------------------------------------------------------ public
    def run_once(
        self, symbols: Optional[Sequence[str]] = None
    ) -> list[SymbolResult]:
        """Run one scan cycle over the selected symbols."""
        now = ensure_utc(self._now())
        selected = self._select(symbols)
        if not selected:
            return []
        state = self._load_state()
        results: list[SymbolResult] = []
        for symbol in selected:
            try:
                results.append(self._process_symbol(symbol, state, now))
            except DataUnavailableError as exc:
                results.append(
                    self._record_unavailable(
                        symbol, now, "MARKET_CLOSED", str(exc)
                    )
                )
            except (VenueRequestError, AdapterAuthError, RateLimitError, AdapterError) as exc:
                results.append(
                    self._record_unavailable(
                        symbol, now, "DATA_ERROR", type(exc).__name__ + ": " + str(exc)
                    )
                )
            except (ConnectionError, OSError) as exc:
                results.append(
                    self._record_unavailable(
                        symbol, now, "DATA_ERROR", type(exc).__name__ + ": " + str(exc)
                    )
                )
            except Exception as exc:  # noqa: BLE001 - one symbol must not stop a cycle
                self._logger.warning(
                    "evidence scan failed for %s (%s)", symbol, type(exc).__name__
                )
                results.append(
                    SymbolResult(
                        symbol=symbol,
                        status="ERROR",
                        detail=type(exc).__name__,
                    )
                )
        return results

    def run_forever(
        self,
        *,
        interval: Optional[int] = None,
        symbols: Optional[Sequence[str]] = None,
        max_cycles: Optional[int] = None,
    ) -> list[SymbolResult]:
        """Loop forever (or ``max_cycles``) without crashing on data errors."""
        delay = self.interval if interval is None else int(interval)
        if delay <= 0:
            raise ValueError("interval must be > 0")
        cycles = 0
        last: list[SymbolResult] = []
        while max_cycles is None or cycles < max_cycles:
            try:
                last = self.run_once(symbols)
            except Exception as exc:  # noqa: BLE001 - keep the accumulator alive
                self._logger.error(
                    "evidence cycle crashed (%s); continuing",
                    type(exc).__name__,
                )
            cycles += 1
            if max_cycles is not None and cycles >= max_cycles:
                break
            self._sleep(delay)
        return last

    # alias for callers that prefer ``run``
    run = run_forever

    def close(self) -> None:
        if self._owns_store:
            self.store.close()

    def __enter__(self) -> "EvidenceRecorder":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --------------------------------------------------------------- selection
    def _select(self, symbols: Optional[Sequence[str]]) -> tuple[str, ...]:
        if not symbols:
            return self.watchlist
        wanted: list[str] = []
        for raw in symbols:
            for part in str(raw).split(","):
                text = part.strip()
                if text and text not in wanted:
                    wanted.append(text)
        return tuple(wanted)

    # ------------------------------------------------------------- state reload
    def _load_state(self) -> _State:
        closed = [
            closed_trade_from_row(row) for row in self.store.closed_trades()
        ]
        closed.sort(key=lambda trade: (trade.exit_time, trade.trade_id))
        account = Account(self.config.initial_balance)
        account.closed = list(closed)
        balance = self.config.initial_balance + sum(
            (trade.net_pnl for trade in closed), ZERO
        )

        open_rows = self.store.open_trades()
        open_trades: dict[str, list[OpenTrade]] = {}
        execs: dict[str, ExecutionModel] = {}
        last_prices: dict[str, Decimal] = {}
        open_meta: dict[tuple[str, str, str], dict[str, object]] = {}
        for row in open_rows:
            spec = spec_from_row(row)
            model = ExecutionModel(
                spec,
                self.config.execution,
                spread=Decimal(row["spread"]),
                commission_per_lot=Decimal(row["commission_per_lot"]),
            )
            trade = open_trade_from_row(row)
            open_trades.setdefault(row["symbol"], []).append(trade)
            execs[row["symbol"]] = model
            last_prices[row["symbol"]] = Decimal(
                row["last_price"] or row["entry_price"]
            )
            open_meta[(row["symbol"], row["timeframe"], row["setup_id"])] = dict(row)
            balance -= Decimal(row["entry_commission"])

        account.balance = balance
        equity = self.config.initial_balance
        peak = self.config.initial_balance
        for trade in closed:
            equity += trade.net_pnl
            peak = max(peak, equity)
        account.peak_equity = peak

        return _State(
            account=account,
            execs=execs,
            open_trades=open_trades,
            last_prices=last_prices,
            open_meta=open_meta,
            setup_keys=self.store.setup_keys(),
        )

    # ---------------------------------------------------------------- one symbol
    def _data_config(self, symbol: str) -> LiveDataConfig:
        return LiveDataConfig(
            symbol=symbol,
            venue=Venue.DERIV,
            h4_count=self.h4_count,
            m15_count=self.m15_count,
            m5_count=self.m5_count,
            page_size=self.page_size,
            paper_min_volume=self.paper_min_volume,
        )

    def _process_symbol(
        self, symbol: str, state: _State, now: datetime
    ) -> SymbolResult:
        item = fetch_symbol_data(self.adapter, self._data_config(symbol))
        if not item.h4 or not item.m15 or not item.m5:
            raise DataUnavailableError(f"incomplete candle history for {symbol}")

        gate = self._market_gate(symbol, item, now)
        if gate is not None:
            return gate

        model = ExecutionModel(
            item.spec,
            self.config.execution,
            spread=item.spread,
            commission_per_lot=item.commission_per_lot,
        )
        state.execs[symbol] = model
        latest = item.m5[-1]
        state.last_prices[symbol] = latest.close

        closed_count = self._track_open_trades(symbol, item, model, state, now)
        evaluation, opened_count = self._evaluate_symbol(
            symbol, item, model, state, now
        )
        self.store.record_evaluation(evaluation, created_at=now)

        return SymbolResult(
            symbol=symbol,
            status=evaluation.decision,
            detail=_truncate(evaluation.reason, 240),
            evaluations=1,
            opened=opened_count,
            closed=closed_count,
            decision=evaluation.decision,
        )

    # -------------------------------------------------------------- open trades
    def _track_open_trades(
        self, symbol: str, item, model: ExecutionModel, state: _State, now: datetime
    ) -> int:
        trades = list(state.open_trades.get(symbol, []))
        if not trades:
            return 0
        latest = item.m5[-1]
        remaining: list[OpenTrade] = []
        closed_count = 0

        for trade in trades:
            key = (symbol, trade.setup_timeframe.value, trade.setup_id)
            meta = state.open_meta.get(key, {})
            valid_until = _parse_dt(meta.get("valid_until"))
            last_checked = _parse_dt(meta.get("last_checked")) or trade.entry_time
            last_candle = None
            resolution = None

            for candle in item.m5:
                if candle.close_time <= last_checked:
                    continue
                if candle.close_time > latest.close_time:
                    break
                last_candle = candle
                resolution = model.resolve_exit(trade, candle)
                if resolution is not None:
                    break

            if resolution is not None:
                closed = close_trade(
                    trade,
                    exit_price=resolution.price,
                    raw_exit_price=resolution.raw_price,
                    exit_time=resolution.time,
                    exit_reason=resolution.reason,
                    gap_fill=resolution.gap_fill,
                    model=model,
                    account=state.account,
                )
                self.store.close_trade(closed, updated_at=now)
                state.open_meta.pop(key, None)
                closed_count += 1
                continue

            # Invalidation: the originating M15 setup TTL has expired and the
            # trade is on the adverse side of its entry. Exit at market.
            if (
                valid_until is not None
                and latest.close_time > valid_until
                and (
                    (trade.side is Side.LONG and latest.close < trade.entry_price)
                    or (trade.side is Side.SHORT and latest.close > trade.entry_price)
                )
            ):
                forced = model.forced_exit(
                    trade, raw_price=latest.close, time=latest.close_time
                )
                closed = close_trade(
                    trade,
                    exit_price=forced.price,
                    raw_exit_price=forced.raw_price,
                    exit_time=forced.time,
                    exit_reason="INVALIDATED",
                    gap_fill=forced.gap_fill,
                    model=model,
                    account=state.account,
                )
                self.store.close_trade(closed, updated_at=now)
                state.open_meta.pop(key, None)
                closed_count += 1
                continue

            new_checked = (
                last_candle.close_time if last_candle is not None else last_checked
            )
            if new_checked > last_checked:
                meta["last_checked"] = new_checked.isoformat()
            meta["last_price"] = str(latest.close)
            state.open_meta[key] = meta
            self.store.mark_open_trade(
                symbol,
                trade.setup_timeframe.value,
                trade.setup_id,
                last_checked=new_checked,
                last_price=latest.close,
                updated_at=now,
            )
            remaining.append(trade)

        state.open_trades[symbol] = remaining
        return closed_count

    # ---------------------------------------------------------------- evaluate
    def _evaluate_symbol(
        self, symbol: str, item, model: ExecutionModel, state: _State, now: datetime
    ) -> tuple[Evaluation, int]:
        cfg = self.config
        setup_timeframe = cfg.smc.setup_timeframe.value
        as_of = item.m5[-1].close_time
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
                as_of=as_of,
                spread_ok=spread_ok,
            )
        except ValueError as exc:
            return (
                Evaluation(
                    as_of=as_of,
                    symbol=symbol,
                    timeframe=setup_timeframe,
                    bias=None,
                    trend=None,
                    setup_found=False,
                    setup_id=None,
                    decision=NO_TRADE,
                    reason=_truncate(f"analysis error: {exc}"),
                ),
                0,
            )

        setup = bundle.setup
        setup_found = bool(setup is not None and setup.valid)
        bias = bundle.bias.bias.value
        trend = bundle.structure.trend.value
        setup_id = setup.setup_id if setup is not None else None

        proposal = build_proposal(
            bundle,
            closed_candles(item.m5, as_of),
            cfg,
            venue=item.venue,
        )
        if proposal is None:
            return (
                Evaluation(
                    as_of=as_of,
                    symbol=symbol,
                    timeframe=setup_timeframe,
                    bias=bias,
                    trend=trend,
                    setup_found=setup_found,
                    setup_id=setup_id,
                    decision=NO_TRADE,
                    reason=self._no_trade_reason(bundle),
                ),
                0,
            )

        risk_price = abs(proposal.entry_price - proposal.stop_loss)
        reward_price = abs(proposal.take_profit - proposal.entry_price)
        planned_r = reward_price / risk_price if risk_price > ZERO else None

        key = (symbol, setup_timeframe, proposal.setup_id)
        if key in state.setup_keys or self.store.has_setup(*key):
            return (
                Evaluation(
                    as_of=as_of,
                    symbol=symbol,
                    timeframe=setup_timeframe,
                    bias=bias,
                    trend=trend,
                    setup_found=True,
                    setup_id=proposal.setup_id,
                    decision=NO_TRADE,
                    reason="duplicate setup: already tracked",
                    entry_price=proposal.entry_price,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    planned_r=planned_r,
                    proposal_id=proposal.proposal_id,
                ),
                0,
            )

        equity_before = mark_to_market(
            state.account.balance,
            state.open_trades,
            state.last_prices,
            state.execs,
            moment=as_of,
        )
        if equity_before <= ZERO:
            return (
                Evaluation(
                    as_of=as_of,
                    symbol=symbol,
                    timeframe=setup_timeframe,
                    bias=bias,
                    trend=trend,
                    setup_found=True,
                    setup_id=proposal.setup_id,
                    decision=NO_TRADE,
                    reason="account equity exhausted before sizing",
                    entry_price=proposal.entry_price,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    planned_r=planned_r,
                    proposal_id=proposal.proposal_id,
                ),
                0,
            )

        request = build_risk_request(
            proposal=proposal,
            account=state.account,
            open_trades=state.open_trades,
            last_price=state.last_prices,
            execs=state.execs,
            config=cfg,
            moment=as_of,
        )
        decision = evaluate(request, cfg.risk)
        if not decision.approved:
            reason = "; ".join(decision.reasons) or ", ".join(
                check.check_id for check in decision.failed_checks
            )
            return (
                Evaluation(
                    as_of=as_of,
                    symbol=symbol,
                    timeframe=setup_timeframe,
                    bias=bias,
                    trend=trend,
                    setup_found=True,
                    setup_id=proposal.setup_id,
                    decision=REJECTED,
                    reason=_truncate(reason or "risk engine rejected the proposal"),
                    entry_price=proposal.entry_price,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    size=decision.final_volume,
                    risk_amount=decision.monetary_risk,
                    planned_r=planned_r,
                    proposal_id=proposal.proposal_id,
                ),
                0,
            )

        approved_volume = decision.final_volume
        if approved_volume is None or approved_volume <= ZERO:
            return (
                Evaluation(
                    as_of=as_of,
                    symbol=symbol,
                    timeframe=setup_timeframe,
                    bias=bias,
                    trend=trend,
                    setup_found=True,
                    setup_id=proposal.setup_id,
                    decision=NO_TRADE,
                    reason="risk engine returned no final volume",
                    entry_price=proposal.entry_price,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    planned_r=planned_r,
                    proposal_id=proposal.proposal_id,
                ),
                0,
            )

        fill_volume = model.executable_volume(approved_volume)
        if fill_volume <= ZERO:
            return (
                Evaluation(
                    as_of=as_of,
                    symbol=symbol,
                    timeframe=setup_timeframe,
                    bias=bias,
                    trend=trend,
                    setup_found=True,
                    setup_id=proposal.setup_id,
                    decision=NO_TRADE,
                    reason="approved volume floors to zero after step/min checks",
                    entry_price=proposal.entry_price,
                    stop_loss=proposal.stop_loss,
                    take_profit=proposal.take_profit,
                    size=fill_volume,
                    risk_amount=decision.monetary_risk,
                    planned_r=planned_r,
                    proposal_id=proposal.proposal_id,
                ),
                0,
            )

        fill = model.entry_fill(
            proposal.entry_price, proposal.side, fill_volume, as_of
        )
        state.account.balance -= fill.commission
        trade = open_from_fill(
            proposal,
            fill,
            decision=decision,
            equity_at_entry=equity_before,
            model=model,
            moment=as_of,
        )
        inserted = self.store.open_trade(
            trade,
            spec=item.spec,
            commission_per_lot=model.commission_per_lot,
            valid_until=setup.valid_until if setup is not None else None,
            opened_at=now,
            last_price=item.m5[-1].close,
        )
        state.open_trades.setdefault(symbol, []).append(trade)
        state.setup_keys.add(key)
        state.open_meta[key] = {
            "valid_until": (
                setup.valid_until.isoformat() if setup is not None else None
            ),
            "last_checked": as_of.isoformat(),
            "last_price": str(item.m5[-1].close),
        }

        return (
            Evaluation(
                as_of=as_of,
                symbol=symbol,
                timeframe=setup_timeframe,
                bias=bias,
                trend=trend,
                setup_found=True,
                setup_id=proposal.setup_id,
                decision=TRADE,
                reason="risk approved; paper trade opened",
                entry_price=proposal.entry_price,
                stop_loss=proposal.stop_loss,
                take_profit=proposal.take_profit,
                size=fill.volume,
                risk_amount=trade.risk_amount,
                planned_r=planned_r,
                proposal_id=proposal.proposal_id,
                decision_id=decision.input_hash,
            ),
            1 if inserted else 0,
        )

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _no_trade_reason(bundle) -> str:
        setup = bundle.setup
        if setup is None:
            return "no setup"
        if not setup.valid:
            invalid = [reason for reason in setup.reasons if "expired" in reason]
            detail = "; ".join(invalid[-2:]) if invalid else "setup not valid"
            return _truncate(f"setup invalid: {detail}")
        confirmation = bundle.confirmation
        if confirmation is None:
            return "no M5 confirmation evaluated"
        if not confirmation.entry_confirmed:
            detail = "; ".join(confirmation.reasons[-3:])
            return _truncate(
                "M5 entry not confirmed"
                + (f": {detail}" if detail else "")
            )
        return "confirmed setup could not be mapped to valid levels"

    def _market_gate(
        self, symbol: str, item, now: datetime
    ) -> Optional[SymbolResult]:
        """Return a NO_TRADE result when the market is closed or data is stale."""
        if self.ignore_market_gate:
            return None

        is_open, market_reason = market_status(
            symbol, now, config=self.market_hours
        )
        if not is_open:
            return self._record_gate(
                symbol,
                now,
                "MARKET_CLOSED",
                f"market closed: {market_reason}",
            )

        for timeframe, candles in (
            (Timeframe.H4, item.h4),
            (Timeframe.M15, item.m15),
            (Timeframe.M5, item.m5),
        ):
            last_close = _last_closed_close_time(candles, now)
            fresh, detail = candle_fresh(
                last_close,
                timeframe.seconds,
                now,
                tolerance=self.freshness_tolerance,
            )
            if not fresh:
                return self._record_gate(
                    symbol,
                    now,
                    "STALE_DATA",
                    f"stale data: {timeframe.value} {detail}",
                )
        return None

    def _record_gate(
        self, symbol: str, now: datetime, status: str, reason: str
    ) -> SymbolResult:
        timeframe = self.config.smc.setup_timeframe.value
        reason = _truncate(reason)
        self.store.record_evaluation(
            Evaluation(
                as_of=now,
                symbol=symbol,
                timeframe=timeframe,
                bias=None,
                trend=None,
                setup_found=False,
                setup_id=None,
                decision=NO_TRADE,
                reason=reason,
            ),
            created_at=now,
        )
        return SymbolResult(
            symbol=symbol,
            status=status,
            detail=_truncate(reason, 240),
            evaluations=1,
            opened=0,
            closed=0,
            decision=NO_TRADE,
        )

    def _record_unavailable(
        self, symbol: str, now: datetime, status: str, detail: str
    ) -> SymbolResult:
        timeframe = self.config.smc.setup_timeframe.value
        reason = _truncate(f"{status.lower()}: {detail}")
        self.store.record_evaluation(
            Evaluation(
                as_of=now,
                symbol=symbol,
                timeframe=timeframe,
                bias=None,
                trend=None,
                setup_found=False,
                setup_id=None,
                decision=NO_TRADE,
                reason=reason,
            ),
            created_at=now,
        )
        return SymbolResult(
            symbol=symbol,
            status=status,
            detail=_truncate(detail, 240),
            evaluations=1,
            decision=NO_TRADE,
        )
