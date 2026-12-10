"""Configurable swing-high / swing-low detection.

Anti-lookahead contract
-----------------------
A pivot at index ``i`` is only a *confirmed* swing once all ``swing_lookback``
bars to its right have closed. ``detect_swings`` therefore never exposes a
candidate pivot before ``confirm_index`` (``confirmed_time = close of that
right-side bar``). Unconfirmed pivots are simply absent from the output.
"""
from __future__ import annotations

from datetime import datetime
from typing import Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import SwingKind
from aeigis.smc.models import SwingPoint
from aeigis.smc.utils import closed_candles


def detect_swings_from_closed(
    candles: Sequence[Candle], config: SMCConfig
) -> list[SwingPoint]:
    lookback = config.swing_lookback
    n = len(candles)
    swings: list[SwingPoint] = []
    if n < 2 * lookback + 1:
        return swings

    for i in range(lookback, n - lookback):
        candle = candles[i]
        neighbours = list(candles[i - lookback : i]) + list(
            candles[i + 1 : i + lookback + 1]
        )
        confirm_index = i + lookback
        confirmed_time = candles[confirm_index].close_time

        if all(candle.high > c.high for c in neighbours):
            neighbour_max = max(c.high for c in neighbours)
            strength = float(candle.high - neighbour_max) / float(candle.high)
            swings.append(
                SwingPoint(
                    symbol=candle.symbol,
                    timeframe=candle.timeframe,
                    index=i,
                    price=candle.high,
                    time=candle.open_time,
                    kind=SwingKind.HIGH,
                    strength=strength,
                    confirm_index=confirm_index,
                    confirmed_time=confirmed_time,
                )
            )

        if all(candle.low < c.low for c in neighbours):
            neighbour_min = min(c.low for c in neighbours)
            strength = float(neighbour_min - candle.low) / float(candle.low)
            swings.append(
                SwingPoint(
                    symbol=candle.symbol,
                    timeframe=candle.timeframe,
                    index=i,
                    price=candle.low,
                    time=candle.open_time,
                    kind=SwingKind.LOW,
                    strength=strength,
                    confirm_index=confirm_index,
                    confirmed_time=confirmed_time,
                )
            )

    swings.sort(key=lambda s: (s.index, s.confirm_index, s.kind.value))
    return swings


def detect_swings(
    candles: Sequence[Candle], config: SMCConfig, as_of: datetime
) -> tuple[SwingPoint, ...]:
    """Return only swings confirmed by ``as_of`` using closed candles."""
    closed = closed_candles(candles, as_of)
    return tuple(detect_swings_from_closed(closed, config))
