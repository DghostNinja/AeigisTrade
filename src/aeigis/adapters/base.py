"""Common adapter interface (ARCHITECTURE §5.1).

Upper layers never branch on venue: every adapter speaks contracts only.
Polling is the baseline; subscriptions are out of scope for Phase 2.
"""
from __future__ import annotations

from datetime import datetime
from typing import Protocol, runtime_checkable

from aeigis.contracts.account import AccountSnapshot, Order, Position
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec, Ticker


@runtime_checkable
class MarketDataAdapter(Protocol):
    """Venue-agnostic market data access."""

    @property
    def venue(self) -> Venue: ...

    def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        count: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        include_forming: bool = True,
    ) -> list[Candle]:
        """Return candles ordered oldest -> newest.

        Raises DataUnavailableError on failure; never fabricates data.
        """
        ...

    def get_ticker(self, symbol: str) -> Ticker: ...

    def get_symbol_spec(self, symbol: str) -> SymbolSpec:
        """Fetch verified instrument specs; must be called before sizing."""
        ...


@runtime_checkable
class AccountDataAdapter(Protocol):
    """Venue account state (OANDA implements this in Phase 2; MT5 later)."""

    def get_account(self) -> AccountSnapshot: ...

    def get_positions(self) -> list[Position]: ...

    def get_orders(self) -> list[Order]: ...
