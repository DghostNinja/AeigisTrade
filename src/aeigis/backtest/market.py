"""Immutable, validated multi-symbol market dataset for backtesting."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Iterable, Mapping, Optional, Sequence

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec
from aeigis.contracts.timestamps import ensure_utc


def _validate_series(
    candles: Sequence[Candle],
    *,
    symbol: str,
    venue: Venue,
    timeframe: Timeframe,
) -> tuple[Candle, ...]:
    ordered = tuple(sorted(candles, key=lambda candle: candle.open_time))
    seen: set[datetime] = set()
    previous: Optional[datetime] = None
    for candle in ordered:
        if candle.symbol != symbol:
            raise ValueError(
                f"candle symbol {candle.symbol!r} != series symbol {symbol!r}"
            )
        if candle.venue is not venue:
            raise ValueError(f"candle venue {candle.venue} != {venue}")
        if candle.timeframe is not timeframe:
            raise ValueError(
                f"candle timeframe {candle.timeframe.value} != {timeframe.value}"
            )
        if not candle.is_closed:
            raise ValueError(
                "backtest datasets must contain closed candles only; "
                f"got an open {timeframe.value} candle at {candle.open_time}"
            )
        if candle.open_time in seen:
            raise ValueError(
                f"duplicate {timeframe.value} candle at {candle.open_time}"
            )
        if previous is not None and candle.open_time <= previous:
            raise ValueError("candles must be strictly ordered by open_time")
        seen.add(candle.open_time)
        previous = candle.open_time
    return ordered


@dataclass(frozen=True)
class SymbolData:
    symbol: str
    venue: Venue
    spec: SymbolSpec
    h4: tuple[Candle, ...]
    m15: tuple[Candle, ...]
    m5: tuple[Candle, ...]
    spread: Optional[Decimal] = None
    commission_per_lot: Optional[Decimal] = None

    def __post_init__(self) -> None:
        if self.spec.symbol != self.symbol:
            raise ValueError(
                f"spec symbol {self.spec.symbol!r} != series symbol {self.symbol!r}"
            )
        if self.spec.venue is not self.venue:
            raise ValueError(f"spec venue {self.spec.venue} != {self.venue}")
        object.__setattr__(
            self,
            "h4",
            _validate_series(
                self.h4, symbol=self.symbol, venue=self.venue, timeframe=Timeframe.H4
            ),
        )
        object.__setattr__(
            self,
            "m15",
            _validate_series(
                self.m15, symbol=self.symbol, venue=self.venue, timeframe=Timeframe.M15
            ),
        )
        object.__setattr__(
            self,
            "m5",
            _validate_series(
                self.m5, symbol=self.symbol, venue=self.venue, timeframe=Timeframe.M5
            ),
        )
        for name in ("spread", "commission_per_lot"):
            value = getattr(self, name)
            if value is not None and Decimal(str(value)) < 0:
                raise ValueError(f"{name} must be >= 0")
        if self.spread is not None:
            object.__setattr__(self, "spread", Decimal(str(self.spread)))
        if self.commission_per_lot is not None:
            object.__setattr__(
                self, "commission_per_lot", Decimal(str(self.commission_per_lot))
            )


@dataclass(frozen=True)
class MarketDataset:
    symbols: tuple[SymbolData, ...]
    dataset_ref: str = "unreferenced"

    def __post_init__(self) -> None:
        if not self.symbols:
            raise ValueError("a market dataset needs at least one symbol")
        names = [item.symbol for item in self.symbols]
        if len(set(names)) != len(names):
            raise ValueError("dataset contains duplicate symbols")
        object.__setattr__(
            self, "symbols", tuple(sorted(self.symbols, key=lambda item: item.symbol))
        )

    @property
    def by_symbol(self) -> dict[str, SymbolData]:
        return {item.symbol: item for item in self.symbols}

    @property
    def data_start(self) -> datetime:
        starts = [
            candle.open_time
            for item in self.symbols
            for candle in (*item.h4, *item.m15, *item.m5)
        ]
        return min(starts)

    @property
    def data_end(self) -> datetime:
        ends = [
            candle.close_time
            for item in self.symbols
            for candle in (*item.h4, *item.m15, *item.m5)
        ]
        return max(ends)

    def decision_times(self) -> tuple[datetime, ...]:
        """Sorted unique M5 close times across every symbol."""
        times = {
            candle.close_time
            for item in self.symbols
            for candle in item.m5
        }
        return tuple(sorted(times))

    def slice(self, start: datetime, end: datetime) -> "MarketDataset":
        """Return the dataset restricted to candles closing in [start, end]."""
        start = ensure_utc(start)
        end = ensure_utc(end)
        if end < start:
            raise ValueError("slice end must not be before start")

        def cut(candles: Sequence[Candle]) -> tuple[Candle, ...]:
            return tuple(
                candle
                for candle in candles
                if start <= candle.close_time <= end
            )

        return MarketDataset(
            symbols=tuple(
                SymbolData(
                    symbol=item.symbol,
                    venue=item.venue,
                    spec=item.spec,
                    h4=cut(item.h4),
                    m15=cut(item.m15),
                    m5=cut(item.m5),
                    spread=item.spread,
                    commission_per_lot=item.commission_per_lot,
                )
                for item in self.symbols
            ),
            dataset_ref=self.dataset_ref,
        )

    def merge(self, other: "MarketDataset") -> "MarketDataset":
        """Concatenate datasets for the same symbols (used to stitch periods)."""
        if {item.symbol for item in self.symbols} != {
            item.symbol for item in other.symbols
        }:
            raise ValueError("datasets must cover the same symbols to merge")
        by_name = other.by_symbol
        merged = []
        for item in self.symbols:
            other_item = by_name[item.symbol]
            merged.append(
                SymbolData(
                    symbol=item.symbol,
                    venue=item.venue,
                    spec=item.spec,
                    h4=item.h4 + other_item.h4,
                    m15=item.m15 + other_item.m15,
                    m5=item.m5 + other_item.m5,
                    spread=item.spread,
                    commission_per_lot=item.commission_per_lot,
                )
            )
        return MarketDataset(
            symbols=tuple(merged),
            dataset_ref=f"{self.dataset_ref}+{other.dataset_ref}",
        )

    @classmethod
    def from_mapping(
        cls,
        data: Mapping[str, Mapping[str, object]],
        *,
        dataset_ref: str = "mapping",
    ) -> "MarketDataset":
        """Build from ``{symbol: {"venue", "spec", "h4", "m15", "m5", ...}}``."""
        symbols = []
        for symbol, values in sorted(data.items()):
            symbols.append(
                SymbolData(
                    symbol=symbol,
                    venue=values["venue"],  # type: ignore[arg-type]
                    spec=values["spec"],  # type: ignore[arg-type]
                    h4=values["h4"],  # type: ignore[arg-type]
                    m15=values["m15"],  # type: ignore[arg-type]
                    m5=values["m5"],  # type: ignore[arg-type]
                    spread=values.get("spread"),  # type: ignore[arg-type]
                    commission_per_lot=values.get("commission_per_lot"),  # type: ignore[arg-type]
                )
            )
        return cls(symbols=tuple(symbols), dataset_ref=dataset_ref)
