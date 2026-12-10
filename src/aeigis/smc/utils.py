"""Shared candle helpers for the SMC engine.

Anti-lookahead boundary: ``closed_candles`` is the only way engine code obtains
candles. It drops the live forming candle and any candle whose *close* has not
yet happened at ``as_of``, regardless of how a venue labelled ``is_closed``.
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from statistics import fmean
from typing import Sequence

from aeigis.contracts.market import Candle
from aeigis.contracts.timestamps import ensure_utc


def closed_candles(candles: Sequence[Candle], as_of: datetime) -> list[Candle]:
    as_of = ensure_utc(as_of)
    ordered = sorted(candles, key=lambda c: c.open_time)
    if not ordered:
        return []
    timeframe = ordered[0].timeframe
    symbol = ordered[0].symbol
    for candle in ordered:
        if candle.timeframe != timeframe or candle.symbol != symbol:
            raise ValueError("candles must share a single symbol and timeframe")
    return [c for c in ordered if c.is_closed and c.close_time <= as_of]


def average_range(candles: Sequence[Candle]) -> Decimal:
    if not candles:
        return Decimal("0")
    total = sum((c.high - c.low for c in candles), Decimal("0"))
    return total / Decimal(len(candles))


def average_range_float(candles: Sequence[Candle]) -> float:
    if not candles:
        return 0.0
    return fmean(float(c.high - c.low) for c in candles)


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
