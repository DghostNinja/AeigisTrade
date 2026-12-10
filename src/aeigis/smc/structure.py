"""BOS / CHoCH detection and trend-versus-range classification.

Structure events are emitted only when a candle *closes* beyond a swing that
was already confirmed at that point in time. The maker of an event can never be
a bar whose right-side confirmation window has not closed, which removes the
classic repainting/lookahead failure mode.
"""
from __future__ import annotations

from datetime import datetime
from typing import Sequence

from aeigis.contracts.market import Candle
from aeigis.smc.config import SMCConfig
from aeigis.smc.enums import Direction, StructureKind, SwingKind, Trend
from aeigis.smc.models import StructureEvent, StructureResult, SwingPoint
from aeigis.smc.swings import detect_swings_from_closed
from aeigis.smc.utils import closed_candles


def _classify_trend(
    swings: Sequence[SwingPoint], events: Sequence[StructureEvent]
) -> Trend:
    highs = [s for s in swings if s.kind is SwingKind.HIGH]
    lows = [s for s in swings if s.kind is SwingKind.LOW]
    if len(highs) >= 2 and len(lows) >= 2:
        h_prev, h_last = highs[-2], highs[-1]
        l_prev, l_last = lows[-2], lows[-1]
        higher_highs = h_last.price > h_prev.price
        higher_lows = l_last.price > l_prev.price
        lower_highs = h_last.price < h_prev.price
        lower_lows = l_last.price < l_prev.price
        if higher_highs and higher_lows:
            return Trend.BULLISH
        if lower_highs and lower_lows:
            return Trend.BEARISH
        return Trend.RANGING
    if events:
        return (
            Trend.BULLISH
            if events[-1].direction is Direction.BULLISH
            else Trend.BEARISH
        )
    return Trend.RANGING


def detect_structure_from_closed(
    candles: Sequence[Candle], config: SMCConfig, as_of: datetime
) -> StructureResult:
    swings = detect_swings_from_closed(candles, config)
    by_confirm: dict[int, list[SwingPoint]] = {}
    for swing in swings:
        by_confirm.setdefault(swing.confirm_index, []).append(swing)

    active_highs: list[SwingPoint] = []
    active_lows: list[SwingPoint] = []
    events: list[StructureEvent] = []
    trend = Trend.RANGING

    for index, candle in enumerate(candles):
        for swing in by_confirm.get(index, ()):
            if swing.kind is SwingKind.HIGH:
                active_highs.append(swing)
            else:
                active_lows.append(swing)

        high_candidates = [s for s in active_highs if s.price < candle.close]
        if high_candidates:
            reference = max(
                high_candidates, key=lambda s: (s.confirm_index, s.index)
            )
            kind = (
                StructureKind.CHOCH
                if trend is Trend.BEARISH
                else StructureKind.BOS
            )
            events.append(
                StructureEvent(
                    event_id=(
                        f"{candle.symbol}:{candle.timeframe.value}:"
                        f"{kind.value}:BULLISH:{index}:{reference.index}"
                    ),
                    symbol=candle.symbol,
                    timeframe=candle.timeframe,
                    kind=kind,
                    direction=Direction.BULLISH,
                    break_index=index,
                    break_time=candle.close_time,
                    break_close=candle.close,
                    reference_price=reference.price,
                    reference_swing=reference,
                    confirmed_time=candle.close_time,
                )
            )
            trend = Trend.BULLISH
            active_highs = [s for s in active_highs if s.price >= candle.close]

        low_candidates = [s for s in active_lows if s.price > candle.close]
        if low_candidates:
            reference = max(
                low_candidates, key=lambda s: (s.confirm_index, s.index)
            )
            kind = (
                StructureKind.CHOCH
                if trend is Trend.BULLISH
                else StructureKind.BOS
            )
            events.append(
                StructureEvent(
                    event_id=(
                        f"{candle.symbol}:{candle.timeframe.value}:"
                        f"{kind.value}:BEARISH:{index}:{reference.index}"
                    ),
                    symbol=candle.symbol,
                    timeframe=candle.timeframe,
                    kind=kind,
                    direction=Direction.BEARISH,
                    break_index=index,
                    break_time=candle.close_time,
                    break_close=candle.close,
                    reference_price=reference.price,
                    reference_swing=reference,
                    confirmed_time=candle.close_time,
                )
            )
            trend = Trend.BEARISH
            active_lows = [s for s in active_lows if s.price <= candle.close]

    final_trend = _classify_trend(swings, events)
    highs = [s.price for s in swings if s.kind is SwingKind.HIGH]
    lows = [s.price for s in swings if s.kind is SwingKind.LOW]
    return StructureResult(
        symbol=candles[0].symbol if candles else "",
        timeframe=candles[0].timeframe if candles else config.setup_timeframe,
        as_of=as_of,
        swings=tuple(swings),
        events=tuple(events),
        trend=final_trend,
        range_high=max(highs) if highs else None,
        range_low=min(lows) if lows else None,
    )


def analyze_structure(
    candles: Sequence[Candle], config: SMCConfig, as_of: datetime
) -> StructureResult:
    closed = closed_candles(candles, as_of)
    return detect_structure_from_closed(closed, config, as_of)
