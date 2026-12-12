"""Server-hydrated risk inputs (Phase 9, P0-4).

The risk engine keeps its existing API: it still consumes a ``RiskRequest``.
What changes is *who builds that request*. ``RiskInputBuilder`` pulls account
equity, positions, realized P&L, peak equity, consecutive losses, kill-switch
state and market-data freshness from server-owned sources. A trade intent can
only supply the proposal fields (symbol, side, entry/SL/TP); it cannot supply
P&L, positions, freshness or the kill switch.

Ports are intentionally small so tests and future broker adapters can provide
deterministic fakes with no network or credentials.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Optional, Protocol, Sequence

from pydantic import BaseModel, ConfigDict, Field, field_validator

from aeigis.contracts.account import AccountSnapshot, Position
from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.market import SymbolSpec
from aeigis.contracts.timestamps import ensure_utc, parse_iso_utc
from aeigis.risk.config import RiskConfig
from aeigis.risk.models import RiskDecision, RiskRequest, TradeOutcome
from aeigis.riskstate.store import ZERO, RiskStateStore


class _FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HydrationError(RuntimeError):
    """A server-owned input needed for a safe risk decision was unavailable."""


def _decimal(value: object) -> Decimal:
    return Decimal(str(value))


def _to_utc(value: object):
    if isinstance(value, str):
        return parse_iso_utc(value)
    return ensure_utc(value)  # type: ignore[arg-type]


def _week_key(moment: datetime) -> str:
    year, week, _ = ensure_utc(moment).isocalendar()
    return f"{year}-W{week:02d}"


class MarketDataStatus(_FrozenModel):
    """Freshness facts supplied by the server market-data layer, not a caller."""

    market_data_time: Optional[datetime] = None
    data_complete: bool = True
    source: str = "market-data-store"

    @field_validator("market_data_time", mode="before")
    @classmethod
    def _utc(cls, value: object) -> Optional[datetime]:
        return None if value is None else _to_utc(value)


class TradeIntent(_FrozenModel):
    """The only caller-supplied part of a risk request: the proposed trade."""

    symbol: str
    venue: Venue
    side: Side
    entry_price: Decimal
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    proposal_id: Optional[str] = None

    @field_validator(
        "entry_price", "stop_loss", "take_profit", mode="before"
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("entry_price", "stop_loss", "take_profit")
    @classmethod
    def _positive(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is not None and value <= ZERO:
            raise ValueError("prices must be > 0")
        return value

    @field_validator("symbol")
    @classmethod
    def _symbol(cls, value: str) -> str:
        text = str(value).strip()
        if not text:
            raise ValueError("symbol must not be empty")
        return text


class ExecutionAssumptions(_FrozenModel):
    """Server-level execution assumptions (spread/commission/slippage)."""

    spread: Optional[Decimal] = None
    commission_per_lot: Optional[Decimal] = None
    slippage_per_side: Decimal = Decimal("0")

    @field_validator(
        "spread", "commission_per_lot", "slippage_per_side", mode="before"
    )
    @classmethod
    def _coerce_decimal(cls, value: object) -> Optional[Decimal]:
        return None if value is None else _decimal(value)

    @field_validator("spread", "commission_per_lot", "slippage_per_side")
    @classmethod
    def _non_negative(cls, value: Optional[Decimal]) -> Optional[Decimal]:
        if value is not None and value < ZERO:
            raise ValueError("execution assumptions must be >= 0")
        return value


class AccountSource(Protocol):
    def get_account(self) -> AccountSnapshot: ...

    def get_positions(self) -> Sequence[Position]: ...


class MarketDataSource(Protocol):
    def get_market_data_status(
        self, symbol: str, venue: Venue
    ) -> MarketDataStatus: ...


class SymbolSpecSource(Protocol):
    def get_symbol_spec(self, symbol: str, venue: Venue) -> SymbolSpec: ...


class RiskContext(_FrozenModel):
    """A fully hydrated request plus the config and provenance used to build it."""

    request: RiskRequest
    config: RiskConfig
    state_key: str
    hydrated_at: datetime
    data_reference: str
    kill_switch_engaged: bool
    sources: dict[str, str] = Field(default_factory=dict)

    @field_validator("hydrated_at", mode="before")
    @classmethod
    def _utc(cls, value: object) -> datetime:
        return _to_utc(value)

    def evaluate(self) -> RiskDecision:
        """Run the unchanged deterministic risk engine on the hydrated request."""
        from aeigis.risk.engine import evaluate

        return evaluate(self.request, self.config)


class RiskInputBuilder:
    """Build a ``RiskRequest`` from server-owned state, never from caller state."""

    def __init__(
        self,
        *,
        store: RiskStateStore,
        account_source: AccountSource,
        market_source: MarketDataSource,
        spec_source: SymbolSpecSource,
        config: Optional[RiskConfig] = None,
        state_key: str = "default",
        execution: Optional[ExecutionAssumptions] = None,
        persist_snapshot: bool = True,
    ) -> None:
        self._store = store
        self._account_source = account_source
        self._market_source = market_source
        self._spec_source = spec_source
        self._config = config or RiskConfig()
        self._state_key = state_key
        self._execution = execution or ExecutionAssumptions()
        self._persist_snapshot = persist_snapshot

    @property
    def config(self) -> RiskConfig:
        return self._config

    @property
    def state_key(self) -> str:
        return self._state_key

    def _spec(self, symbol: str, venue: Venue) -> SymbolSpec:
        try:
            spec = self._spec_source.get_symbol_spec(symbol, venue)
        except Exception as exc:  # noqa: BLE001 - convert any source failure
            raise HydrationError(
                f"symbol spec unavailable for {symbol}/{venue.value}"
            ) from exc
        if spec is None:
            raise HydrationError(
                f"symbol spec unavailable for {symbol}/{venue.value}"
            )
        return spec

    def _market_status(self, symbol: str, venue: Venue) -> MarketDataStatus:
        try:
            status = self._market_source.get_market_data_status(symbol, venue)
        except Exception as exc:  # noqa: BLE001
            raise HydrationError(
                f"market-data status unavailable for {symbol}/{venue.value}"
            ) from exc
        if status is None:
            raise HydrationError(
                f"market-data status unavailable for {symbol}/{venue.value}"
            )
        return status

    def build(self, intent: TradeIntent, *, as_of: datetime) -> RiskContext:
        moment = ensure_utc(as_of)
        try:
            account = self._account_source.get_account()
            positions = tuple(self._account_source.get_positions())
        except Exception as exc:  # noqa: BLE001
            raise HydrationError("account/position state unavailable") from exc
        if account is None:
            raise HydrationError("account snapshot unavailable")

        if self._persist_snapshot:
            self._store.sync_account(
                self._state_key,
                equity=account.equity,
                balance=account.balance,
                positions=positions,
                as_of=account.timestamp,
                updated_at=moment,
            )

        state = self._store.get_state(self._state_key)
        day_key = moment.date().isoformat()
        week_key = _week_key(moment)
        realized_day = (
            state.realized_pnl_day
            if state is not None and state.day_key == day_key
            else ZERO
        )
        realized_week = (
            state.realized_pnl_week
            if state is not None and state.week_key == week_key
            else ZERO
        )
        consecutive = state.consecutive_losses if state is not None else 0
        previous_volume = (
            state.previous_trade_volume if state is not None else None
        )
        previous_risk = (
            state.previous_trade_risk if state is not None else None
        )
        peak_equity = max(
            state.peak_equity if state is not None else account.equity,
            account.equity,
        )
        # The engine only reads ``won`` for streak protection; represent the
        # persisted losing streak explicitly instead of asking a caller.
        recent_outcomes = tuple(
            TradeOutcome(won=False, pnl=ZERO) for _ in range(consecutive)
        )

        existing_exposure = ZERO
        for position in positions:
            spec = self._spec(position.symbol, position.venue)
            existing_exposure += (
                position.volume * position.entry_price * spec.contract_size
            )

        spec = self._spec(intent.symbol, intent.venue)
        market = self._market_status(intent.symbol, intent.venue)
        kill_status = self._store.kill_switch_status()

        spread = (
            self._execution.spread
            if self._execution.spread is not None
            else spec.spread_typical
        )
        commission = (
            self._execution.commission_per_lot
            if self._execution.commission_per_lot is not None
            else spec.commission_per_lot
        )

        request = RiskRequest(
            symbol=intent.symbol,
            venue=intent.venue,
            side=intent.side,
            entry_price=intent.entry_price,
            stop_loss=intent.stop_loss,
            take_profit=intent.take_profit,
            spec=spec,
            equity=account.equity,
            balance=account.balance,
            free_margin=account.free_margin,
            account_leverage=account.leverage,
            open_positions=positions,
            realized_pnl_today=realized_day,
            realized_pnl_week=realized_week,
            peak_equity=peak_equity,
            recent_outcomes=recent_outcomes,
            previous_trade_volume=previous_volume,
            previous_trade_risk=previous_risk,
            existing_exposure=existing_exposure,
            spread=spread,
            commission_per_lot=commission,
            slippage_per_side=self._execution.slippage_per_side,
            session_time=moment,
            market_data_time=market.market_data_time,
            data_complete=market.data_complete,
            kill_switch=kill_status.engaged,
        )
        return RiskContext(
            request=request,
            config=self._config,
            state_key=self._state_key,
            hydrated_at=moment,
            data_reference=(
                f"account:{account.account_id}|market:{market.source}"
            ),
            kill_switch_engaged=kill_status.engaged,
            sources={
                "account": "server",
                "positions": "server",
                "risk_state": "sqlite",
                "market_data": market.source,
                "kill_switch": "sqlite:append-only",
            },
        )


def evaluate_context(context: RiskContext) -> RiskDecision:
    """Convenience helper; identical to ``context.evaluate()``."""
    return context.evaluate()
