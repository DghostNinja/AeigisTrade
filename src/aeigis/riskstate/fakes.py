"""Deterministic in-memory ports for tests and offline development (P0-4).

These fakes satisfy the hydration protocols without any broker, network or
credentials. They are intentionally dumb: no market simulation, no fills.
"""
from __future__ import annotations

from typing import Mapping, Optional, Sequence

from aeigis.contracts.account import AccountSnapshot, Position
from aeigis.contracts.enums import Venue
from aeigis.contracts.market import SymbolSpec
from aeigis.riskstate.hydration import MarketDataStatus


class StaticAccountSource:
    def __init__(
        self,
        account: AccountSnapshot,
        positions: Optional[Sequence[Position]] = None,
    ) -> None:
        self._account = account
        self._positions = tuple(
            account.open_positions if positions is None else positions
        )

    def get_account(self) -> AccountSnapshot:
        return self._account

    def get_positions(self) -> tuple[Position, ...]:
        return self._positions


class StaticMarketSource:
    def __init__(
        self,
        statuses: Mapping[tuple[str, Venue], MarketDataStatus],
        *,
        default: Optional[MarketDataStatus] = None,
    ) -> None:
        self._statuses = dict(statuses)
        self._default = default

    def get_market_data_status(
        self, symbol: str, venue: Venue
    ) -> MarketDataStatus:
        status = self._statuses.get((symbol, venue))
        if status is not None:
            return status
        if self._default is not None:
            return self._default
        return MarketDataStatus(market_data_time=None, data_complete=False)


class StaticSymbolSpecSource:
    def __init__(self, specs: Mapping[tuple[str, Venue], SymbolSpec]) -> None:
        self._specs = dict(specs)

    def get_symbol_spec(self, symbol: str, venue: Venue) -> SymbolSpec:
        try:
            return self._specs[(symbol, venue)]
        except KeyError as exc:
            raise KeyError(f"no fake spec for {symbol}/{venue.value}") from exc
