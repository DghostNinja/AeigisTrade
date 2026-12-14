"""Live candlestick chart payloads and SMC overlays for the dashboard.

This module bridges three read-only sources:

* the production SMC engine (``aeigis.smc``) for structure, order blocks,
  fair value gaps, bias and setups,
* the working Deriv market-data adapter for closed H4/M15/M5 candles,
* the SQLite market-data cache so regeneration works offline.

Every function is pure except :func:`load_market_candles`, which writes only to
its own candle-cache database. The dashboard journal is never modified.
"""
from __future__ import annotations

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Optional, Sequence

from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle
from aeigis.contracts.timestamps import now_utc
from aeigis.data.store import MarketDataStore
from aeigis.smc import (
    AnalysisBundle,
    ChartAnnotations,
    Direction,
    OBStatus,
    SMCConfig,
    StructureResult,
    analyze,
    analyze_structure,
    build_annotations,
    build_order_blocks,
    detect_fvgs,
)

# Full technical-analysis ladder shown by the dashboard, fastest to slowest.
CHART_TIMEFRAMES: tuple[Timeframe, ...] = (
    Timeframe.M1,
    Timeframe.M3,
    Timeframe.M5,
    Timeframe.M10,
    Timeframe.M15,
    Timeframe.M30,
    Timeframe.H1,
    Timeframe.H2,
    Timeframe.H4,
    Timeframe.H8,
    Timeframe.D1,
)
# The production strategy stays on its existing H4/M15/M5 multi-timeframe path.
STRATEGY_TIMEFRAMES: tuple[Timeframe, ...] = (
    Timeframe.H4,
    Timeframe.M15,
    Timeframe.M5,
)
CHART_BAR_COUNTS: dict[Timeframe, int] = {
    Timeframe.M1: 700,
    Timeframe.M3: 700,
    Timeframe.M5: 700,
    Timeframe.M10: 650,
    Timeframe.M15: 500,
    Timeframe.M30: 500,
    Timeframe.H1: 450,
    Timeframe.H2: 350,
    Timeframe.H4: 300,
    Timeframe.H8: 300,
    Timeframe.D1: 300,
}
def _traded_display_symbols() -> tuple[str, ...]:
    """Chart symbols follow the watchlist the live loops actually trade.

    These were hardcoded to EUR/USD, BTC/USD, ETH/USD from the first paper
    session, so the dashboard kept offering instruments the system no longer
    trades and hid the ones it does. Deriving them from the analyst watchlist
    means one edit changes the loops and the chart selector together.
    """
    try:
        from aeigis.adapters.deriv import from_deriv_symbol
        from aeigis.analyst.config import DEFAULT_WATCHLIST

        items = [
            part.strip() for part in str(DEFAULT_WATCHLIST).split(",") if part.strip()
        ]
        names = [from_deriv_symbol(item) for item in items]
        if names:
            return tuple(names)
    except Exception:  # noqa: BLE001 - the dashboard must render regardless
        pass
    return ("EUR/GBP", "GBP/USD", "USD/CAD", "BTC/USD")


DEFAULT_CHART_SYMBOLS: tuple[str, ...] = _traded_display_symbols()
STALE_PERIODS = 2
# Clean defaults: keep the chart readable by drawing only the newest structure
# lines and labelling only the most recent handful.
MAX_STRUCTURE_EVENTS = 8
RECENT_STRUCTURE_LABELS = 3
RECENT_STRUCTURE_MARKERS = 4

CHART_LAYERS: tuple[dict[str, object], ...] = (
    {"id": "order_blocks", "label": "Order Blocks", "default": True},
    {"id": "structure", "label": "BOS/CHoCH", "default": True},
    {"id": "fvg", "label": "FVG", "default": False},
    {"id": "swings", "label": "Swing points", "default": False},
    {"id": "trade", "label": "Trade levels", "default": True},
    {"id": "equilibrium", "label": "Equilibrium", "default": True},
)
DEFAULT_LAYER_STATE: dict[str, bool] = {
    str(layer["id"]): bool(layer["default"]) for layer in CHART_LAYERS
}

_BULL = "#1f9d55"
_BEAR = "#d64545"
_AMBER = "#d97706"
_NEUTRAL = "#6b7280"
_FAINT = "#4b5563"
_ENTRY = "#5eead4"
_STOP = "#f87171"
_TARGET = "#34d399"

_OB_STATUS_COLORS = {
    OBStatus.FRESH: None,
    OBStatus.PARTIALLY_MITIGATED: _AMBER,
    OBStatus.FULLY_MITIGATED: _NEUTRAL,
    OBStatus.INVALIDATED: _FAINT,
}

_NON_DASHES = ("\u2012", "\u2013", "\u2014", "\u2015", "\u2212")


def _clean(value: str) -> str:
    for char in _NON_DASHES:
        value = value.replace(char, "-")
    return value


def _epoch(value: datetime) -> int:
    return int(value.timestamp())


def _float(value: object) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _direction_color(direction: Direction) -> str:
    return _BULL if direction is Direction.BULLISH else _BEAR


def _status_from_label(label: str) -> Optional[str]:
    for status in OBStatus:
        if f"({status.value})" in label:
            return status.value
    return None


def _marker_shape(label: str, kind: str) -> tuple[str, str]:
    upper = label.upper()
    bullish = "BULLISH" in upper or "LONG" in upper
    bearish = "BEARISH" in upper or "SHORT" in upper
    if kind in {"SETUP", "BOS", "CHOCH", "CHoCH"}:
        if bullish:
            return "arrowUp", "belowBar"
        if bearish:
            return "arrowDown", "aboveBar"
    return "circle", "aboveBar"


def _sorted_markers(markers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        markers,
        key=lambda item: (int(item["time"]), str(item.get("text") or "")),
    )


def build_chart_bars(candles: Sequence[Candle]) -> list[dict[str, Any]]:
    """Convert closed candles to ascending, unique Lightweight Charts bars."""
    bucket: dict[int, Candle] = {}
    for candle in candles:
        if not candle.is_closed:
            continue
        bucket[_epoch(candle.open_time)] = candle
    bars: list[dict[str, Any]] = []
    for timestamp in sorted(bucket):
        candle = bucket[timestamp]
        bars.append(
            {
                "time": timestamp,
                "open": float(candle.open),
                "high": float(candle.high),
                "low": float(candle.low),
                "close": float(candle.close),
                "volume": float(candle.volume),
            }
        )
    return bars


def overlays_from_annotations(annotations: ChartAnnotations) -> dict[str, Any]:
    """Map engine chart annotations to Lightweight Charts overlay primitives."""
    boxes: list[dict[str, Any]] = []
    markers: list[dict[str, Any]] = []
    price_lines: list[dict[str, Any]] = []

    for zone in annotations.zones:
        boxes.append(
            {
                "kind": zone.kind,
                "label": _clean(zone.label),
                "startTime": _epoch(zone.start),
                "endTime": _epoch(zone.end),
                "low": float(zone.low),
                "high": float(zone.high),
                "color": zone.color,
                "status": _status_from_label(zone.label),
            }
        )

    for marker in annotations.markers:
        if marker.kind == "EQUILIBRIUM":
            price_lines.append(
                {
                    "kind": marker.kind,
                    "title": "Equilibrium",
                    "price": float(marker.price),
                    "color": marker.color,
                    "lineStyle": 2,
                }
            )
            continue
        shape, position = _marker_shape(marker.label, marker.kind)
        markers.append(
            {
                "kind": marker.kind,
                "time": _epoch(marker.time),
                "price": float(marker.price),
                "color": marker.color,
                "text": _clean(marker.label),
                "shape": shape,
                "position": position,
            }
        )

    return {
        "boxes": boxes,
        "segments": [],
        "markers": _sorted_markers(markers),
        "priceLines": price_lines,
    }


def structure_overlays(structure: StructureResult) -> dict[str, Any]:
    """Map recent BOS/CHoCH events to short trend lines and swings to markers."""
    segments: list[dict[str, Any]] = []
    for event in list(structure.events)[-MAX_STRUCTURE_EVENTS:]:
        kind = event.kind.value
        segments.append(
            {
                "kind": kind,
                "label": _clean(kind),
                "title": _clean(f"{kind} {event.direction.value}"),
                "direction": event.direction.value,
                "startTime": _epoch(event.reference_swing.time),
                "startPrice": float(event.reference_price),
                "endTime": _epoch(event.break_time),
                "endPrice": float(event.break_close),
                "color": _direction_color(event.direction),
            }
        )

    markers: list[dict[str, Any]] = []
    for swing in structure.swings[-80:]:
        bullish = swing.kind.value == "LOW"
        markers.append(
            {
                "kind": "SWING",
                "time": _epoch(swing.time),
                "price": float(swing.price),
                "color": _BULL if bullish else _BEAR,
                "text": "Swing low" if bullish else "Swing high",
                "shape": "arrowUp" if bullish else "arrowDown",
                "position": "belowBar" if bullish else "aboveBar",
            }
        )
    return {
        "boxes": [],
        "segments": segments,
        "markers": _sorted_markers(markers),
        "priceLines": [],
    }


def _empty_overlays() -> dict[str, Any]:
    return {"boxes": [], "segments": [], "markers": [], "priceLines": []}


def _merge_overlays(*items: dict[str, Any]) -> dict[str, Any]:
    merged = _empty_overlays()
    for item in items:
        merged["boxes"].extend(item.get("boxes") or [])
        merged["segments"].extend(item.get("segments") or [])
        merged["markers"].extend(item.get("markers") or [])
        merged["priceLines"].extend(item.get("priceLines") or [])
    merged["markers"] = _sorted_markers(merged["markers"])
    return merged


def layer_config() -> dict[str, Any]:
    """Return the client layer definitions and clean declutter defaults."""
    return {
        "definitions": [dict(layer) for layer in CHART_LAYERS],
        "defaults": dict(DEFAULT_LAYER_STATE),
    }


def _newest_value(items: Sequence[dict[str, Any]], key: str) -> Optional[int]:
    newest: Optional[int] = None
    for item in items:
        value = item.get(key)
        if value is None:
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if newest is None or number > newest:
            newest = number
    return newest


def _recent_cutoff(
    items: Sequence[dict[str, Any]], key: str, count: int
) -> Optional[int]:
    values = sorted(
        {
            int(item[key])
            for item in items
            if item.get(key) is not None
        }
    )
    if not values:
        return None
    index = min(max(1, count), len(values))
    return values[-index]


def _short_structure_text(kind: str, text: object) -> str:
    upper = str(text or "").upper()
    if "CHOCH" in upper or kind.upper() == "CHOCH":
        return "CHoCH"
    if "BOS" in upper or kind.upper() == "BOS":
        return "BOS"
    if kind == "ZONE_TOUCH":
        return "Touch"
    if kind == "SETUP":
        return "SETUP"
    return ""


def declutter_overlays(
    overlays: dict[str, Any],
    layers: Optional[dict[str, bool]] = None,
    *,
    declutter: bool = True,
) -> dict[str, Any]:
    """Filter chart overlays for the client layer toggles.

    Clean defaults keep trade levels, the newest order block, BOS/CHoCH and the
    equilibrium line. FVG, swing labels and older order blocks stay hidden until
    the user switches them on. The most recent order block and structure event
    are marked ``emphasis`` so the active setup stands out.
    """
    state = dict(DEFAULT_LAYER_STATE)
    if layers:
        for key, value in layers.items():
            if key in state:
                state[key] = bool(value)
    result = _empty_overlays()

    boxes = [box for box in overlays.get("boxes") or () if isinstance(box, dict)]
    order_blocks = [
        box for box in boxes if box.get("kind") == "ORDER_BLOCK"
    ]
    latest_ob = _newest_value(order_blocks, "startTime")
    for box in boxes:
        kind = box.get("kind")
        if kind == "ORDER_BLOCK" and state["order_blocks"]:
            if declutter and latest_ob is not None and box.get("startTime") != latest_ob:
                continue
            item = dict(box)
            item["title"] = box.get("label") or "Order block"
            item["label"] = "OB"
            item["emphasis"] = box.get("startTime") == latest_ob
            result["boxes"].append(item)
        elif kind == "FVG" and state["fvg"]:
            item = dict(box)
            item["title"] = box.get("label") or "Fair value gap"
            item["label"] = "FVG"
            result["boxes"].append(item)

    segments = [
        segment
        for segment in overlays.get("segments") or ()
        if isinstance(segment, dict)
    ]
    if declutter:
        segments = segments[-MAX_STRUCTURE_EVENTS:]
    latest_event = _newest_value(segments, "endTime")
    label_cutoff = (
        _recent_cutoff(segments, "endTime", RECENT_STRUCTURE_LABELS)
        if declutter
        else None
    )
    if state["structure"]:
        for segment in segments:
            item = dict(segment)
            end_time = segment.get("endTime")
            item["title"] = (
                segment.get("title")
                or segment.get("label")
                or segment.get("kind")
                or ""
            )
            item["label"] = str(segment.get("kind") or "BOS")
            item["emphasis"] = end_time == latest_event
            try:
                recent = label_cutoff is not None and int(end_time) >= label_cutoff
            except (TypeError, ValueError):
                recent = False
            item["labelVisible"] = item["emphasis"] or recent
            result["segments"].append(item)

    markers = [
        marker
        for marker in overlays.get("markers") or ()
        if isinstance(marker, dict)
    ]
    structure_kinds = {"BOS", "CHOCH", "CHoCH", "SETUP", "ZONE_TOUCH"}
    structure_markers = [
        marker
        for marker in markers
        if str(marker.get("kind") or "") in structure_kinds
    ]
    marker_cutoff = (
        _recent_cutoff(structure_markers, "time", RECENT_STRUCTURE_MARKERS)
        if declutter
        else None
    )
    for marker in markers:
        kind = str(marker.get("kind") or "")
        if kind == "SWING":
            if not state["swings"]:
                continue
            item = dict(marker)
            item["text"] = "" if declutter else item.get("text", "")
        elif kind == "TRADE_ENTRY":
            if not state["trade"]:
                continue
            item = dict(marker)
        elif kind in structure_kinds:
            if not state["structure"]:
                continue
            item = dict(marker)
            if declutter:
                try:
                    recent = (
                        marker_cutoff is not None
                        and int(item.get("time")) >= marker_cutoff
                    )
                except (TypeError, ValueError):
                    recent = False
                item["text"] = (
                    _short_structure_text(kind, item.get("text"))
                    if recent
                    else ""
                )
        else:
            item = dict(marker)
        result["markers"].append(item)
    if declutter and state["swings"]:
        swings = [item for item in result["markers"] if item.get("kind") == "SWING"]
        swings.sort(key=lambda item: int(item.get("time") or 0))
        keep = {id(item) for item in swings[-24:]}
        result["markers"] = [
            item
            for item in result["markers"]
            if item.get("kind") != "SWING" or id(item) in keep
        ]

    for line in overlays.get("priceLines") or ():
        if not isinstance(line, dict):
            continue
        kind = str(line.get("kind") or "")
        if kind == "EQUILIBRIUM":
            if state["equilibrium"]:
                result["priceLines"].append(dict(line))
        elif kind in {"ENTRY", "STOP", "TARGET"}:
            if state["trade"]:
                result["priceLines"].append(dict(line))
        else:
            result["priceLines"].append(dict(line))

    return result


def overlays_from_bundle(bundle: AnalysisBundle) -> dict[str, Any]:
    """Map a production SMC analysis bundle to chart overlays."""
    boxes: list[dict[str, Any]] = []
    for block in bundle.order_blocks:
        base = _direction_color(block.direction)
        color = _OB_STATUS_COLORS.get(block.status) or base
        boxes.append(
            {
                "kind": "ORDER_BLOCK",
                "label": _clean(f"OB {block.direction.value} {block.status.value}"),
                "startTime": _epoch(block.formed_time),
                "endTime": _epoch(bundle.as_of),
                "low": float(block.low),
                "high": float(block.high),
                "color": color,
                "status": block.status.value,
            }
        )
    for gap in bundle.fair_value_gaps:
        if gap.filled:
            continue
        boxes.append(
            {
                "kind": "FVG",
                "label": _clean(f"FVG {gap.direction.value}"),
                "startTime": _epoch(gap.formed_time),
                "endTime": _epoch(bundle.as_of),
                "low": float(gap.lower),
                "high": float(gap.upper),
                "color": _direction_color(gap.direction),
                "status": "FILLED" if gap.filled else "OPEN",
            }
        )

    annotation_overlays = overlays_from_annotations(build_annotations(bundle))
    annotation_overlays["boxes"] = []
    structure = structure_overlays(bundle.structure)

    confirmation = _empty_overlays()
    if bundle.confirmation is not None and bundle.confirmation.zone_touch_time:
        confirmation["markers"].append(
            {
                "kind": "ZONE_TOUCH",
                "time": _epoch(bundle.confirmation.zone_touch_time),
                "price": float(bundle.setup.ob_low) if bundle.setup else None,
                "color": _NEUTRAL,
                "text": "M5 zone touch",
                "shape": "circle",
                "position": "aboveBar",
            }
        )

    merged = _merge_overlays(
        {"boxes": boxes, "segments": [], "markers": [], "priceLines": []},
        annotation_overlays,
        structure,
        confirmation,
    )
    return merged


def _equilibrium_line(bundle: AnalysisBundle) -> dict[str, Any]:
    equilibrium = bundle.bias.premium_discount.equilibrium
    return {
        "kind": "EQUILIBRIUM",
        "title": "H4 equilibrium",
        "price": float(equilibrium),
        "color": _NEUTRAL,
        "lineStyle": 2,
    }


def _bar_time(bars: Sequence[dict[str, Any]], value: datetime) -> Optional[int]:
    if not bars:
        return None
    target = _epoch(value)
    if target < bars[0]["time"]:
        return None
    chosen = bars[0]["time"]
    for bar in bars:
        if bar["time"] <= target:
            chosen = bar["time"]
        else:
            break
    return int(chosen)


def trade_overlays(
    trade: Optional[dict[str, Any]],
    bars: Sequence[dict[str, Any]],
) -> dict[str, Any]:
    """Map the latest journal trade for a symbol to price lines and a marker."""
    overlays = _empty_overlays()
    if trade is None or not bars:
        return overlays

    for key, title, color, style in (
        ("entry", "Entry", _ENTRY, 0),
        ("stop", "SL", _STOP, 2),
        ("target", "TP", _TARGET, 2),
    ):
        price = _float(trade.get(key))
        if price is not None:
            overlays["priceLines"].append(
                {
                    "kind": key.upper(),
                    "title": title,
                    "price": price,
                    "color": color,
                    "lineStyle": style,
                }
            )

    entry = _float(trade.get("entry"))
    entry_time = trade.get("time")
    if entry is not None and entry_time:
        try:
            parsed = datetime.fromisoformat(str(entry_time).replace("Z", "+00:00"))
        except ValueError:
            parsed = None
        if parsed is not None:
            aligned = _bar_time(bars, parsed)
            if aligned is not None:
                side = str(trade.get("side") or "").upper()
                bullish = side in {"LONG", "BUY"}
                overlays["markers"].append(
                    {
                        "kind": "TRADE_ENTRY",
                        "time": aligned,
                        "price": entry,
                        "color": _ENTRY,
                        "text": _clean(f"Entry {side}".strip()),
                        "shape": "arrowUp" if bullish else "arrowDown",
                        "position": "belowBar" if bullish else "aboveBar",
                    }
                )
    overlays["markers"] = _sorted_markers(overlays["markers"])
    return overlays


def _latest_trades(trades: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for trade in trades:
        symbol = str(trade.get("symbol") or "")
        if not symbol:
            continue
        current = latest.get(symbol)
        when = str(trade.get("time") or "")
        if current is None or when >= str(current.get("time") or ""):
            latest[symbol] = trade
    return latest


def _select_default(
    trades: Sequence[dict[str, Any]],
    symbols: Sequence[str],
    timeframes: Sequence[Timeframe],
) -> dict[str, str]:
    allowed_timeframes = {timeframe.value for timeframe in timeframes}
    if trades:
        newest = max(trades, key=lambda item: str(item.get("time") or ""))
        symbol = str(newest.get("symbol") or "")
        timeframe = str(newest.get("timeframe") or "").upper()
        if symbol in symbols and timeframe in allowed_timeframes:
            return {"symbol": symbol, "timeframe": timeframe}
        if symbol in symbols:
            return {"symbol": symbol, "timeframe": Timeframe.M15.value}
    return {
        "symbol": symbols[0] if symbols else "",
        "timeframe": Timeframe.M15.value,
    }


def _series_summary(bundle: Optional[AnalysisBundle]) -> dict[str, Any]:
    if bundle is None:
        return {}
    setup = bundle.setup
    return {
        "asOf": _epoch(bundle.as_of),
        "timeframe": bundle.structure.timeframe.value,
        "bias": bundle.bias.bias.value,
        "trend": bundle.structure.trend.value,
        "setup": (
            f"{setup.direction.value} {setup.ob_status.value}"
            if setup is not None
            else "NONE"
        ),
        "setupValid": bool(setup.valid) if setup is not None else False,
        "orderBlocks": len(bundle.order_blocks),
        "fvgs": sum(1 for gap in bundle.fair_value_gaps if not gap.filled),
        "events": len(bundle.structure.events),
    }


def single_timeframe_overlays(
    candles: Sequence[Candle],
    config: SMCConfig,
    as_of: datetime,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute swings, BOS/CHoCH, order blocks and FVGs on one timeframe."""
    overlays = _empty_overlays()
    summary: dict[str, Any] = {"timeframe": "", "trend": "RANGING"}
    if not candles:
        return overlays, summary
    try:
        structure = analyze_structure(candles, config, as_of)
    except ValueError:
        return overlays, summary
    try:
        blocks = build_order_blocks(candles, structure, config, as_of)
    except ValueError:
        blocks = ()
    try:
        gaps = detect_fvgs(candles, config, as_of)
    except ValueError:
        gaps = ()

    boxes: list[dict[str, Any]] = []
    for block in blocks:
        base = _direction_color(block.direction)
        color = _OB_STATUS_COLORS.get(block.status) or base
        boxes.append(
            {
                "kind": "ORDER_BLOCK",
                "label": _clean(
                    f"OB {block.direction.value} {block.status.value}"
                ),
                "startTime": _epoch(block.formed_time),
                "endTime": _epoch(as_of),
                "low": float(block.low),
                "high": float(block.high),
                "color": color,
                "status": block.status.value,
            }
        )
    for gap in gaps:
        if gap.filled:
            continue
        boxes.append(
            {
                "kind": "FVG",
                "label": _clean(f"FVG {gap.direction.value}"),
                "startTime": _epoch(gap.formed_time),
                "endTime": _epoch(as_of),
                "low": float(gap.lower),
                "high": float(gap.upper),
                "color": _direction_color(gap.direction),
                "status": "OPEN",
            }
        )

    overlays = _merge_overlays(
        structure_overlays(structure),
        {"boxes": boxes, "segments": [], "markers": [], "priceLines": []},
    )
    summary = {
        "asOf": _epoch(as_of),
        "timeframe": structure.timeframe.value,
        "bias": "n/a",
        "trend": structure.trend.value,
        "setup": "NONE",
        "setupValid": False,
        "orderBlocks": len(blocks),
        "fvgs": sum(1 for gap in gaps if not gap.filled),
        "events": len(structure.events),
    }
    return overlays, summary


def build_chart_series(
    symbol: str,
    timeframe: Timeframe,
    candles: Sequence[Candle],
    *,
    bundle: Optional[AnalysisBundle] = None,
    m5_structure: Optional[StructureResult] = None,
    trade: Optional[dict[str, Any]] = None,
    config: Optional[SMCConfig] = None,
) -> dict[str, Any]:
    """Build one symbol/timeframe chart payload with candles and overlays."""
    bars = build_chart_bars(candles)
    cfg = config or SMCConfig()
    overlays = _empty_overlays()
    summary = _series_summary(bundle)
    strategy_overlay = False
    if timeframe is Timeframe.H4 and bundle is not None:
        overlays = _merge_overlays(structure_overlays(bundle.bias.structure))
        overlays["priceLines"].append(_equilibrium_line(bundle))
        strategy_overlay = True
    elif timeframe is Timeframe.M15 and bundle is not None:
        overlays = overlays_from_bundle(bundle)
        strategy_overlay = True
    elif timeframe is Timeframe.M5 and m5_structure is not None:
        overlays = structure_overlays(m5_structure)
        if bundle is not None and bundle.confirmation is not None:
            touch = bundle.confirmation.zone_touch_time
            price = bundle.setup.ob_low if bundle.setup is not None else None
            if touch is not None and price is not None:
                overlays["markers"].append(
                    {
                        "kind": "ZONE_TOUCH",
                        "time": _epoch(touch),
                        "price": float(price),
                        "color": _NEUTRAL,
                        "text": "M5 zone touch",
                        "shape": "circle",
                        "position": "aboveBar",
                    }
                )
                overlays["markers"] = _sorted_markers(overlays["markers"])
        strategy_overlay = True

    if not strategy_overlay and candles:
        as_of = max(candle.close_time for candle in candles)
        single_overlays, summary = single_timeframe_overlays(
            candles, cfg, as_of
        )
        overlays = single_overlays

    overlays = _merge_overlays(overlays, trade_overlays(trade, bars))
    if not summary:
        summary = {"timeframe": timeframe.value}
    return {
        "symbol": symbol,
        "timeframe": timeframe.value,
        "bars": bars,
        "overlays": overlays,
        "summary": summary,
    }


def build_chart_payload(
    market: dict[tuple[str, Timeframe], Sequence[Candle]],
    *,
    symbols: Sequence[str] = DEFAULT_CHART_SYMBOLS,
    timeframes: Sequence[Timeframe] = CHART_TIMEFRAMES,
    trades: Optional[Sequence[dict[str, Any]]] = None,
    config: Optional[SMCConfig] = None,
    cache_info: Optional[dict[str, Any]] = None,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Run the production SMC MTF analysis and build the dashboard payload."""
    cfg = config or SMCConfig()
    trade_list = list(trades or ())
    latest = _latest_trades(trade_list)
    generated_at = now or now_utc()
    series: dict[str, dict[str, Any]] = {}

    for symbol in symbols:
        h4 = tuple(market.get((symbol, Timeframe.H4), ()))
        m15 = tuple(market.get((symbol, Timeframe.M15), ()))
        m5 = tuple(market.get((symbol, Timeframe.M5), ()))
        all_candles = (*h4, *m15, *m5)
        bundle: Optional[AnalysisBundle] = None
        m5_structure: Optional[StructureResult] = None
        if h4 and m15 and m5:
            as_of = max(candle.close_time for candle in all_candles)
            try:
                bundle = analyze(
                    symbol, h4, m15, m5, cfg, as_of=as_of
                )
            except ValueError:
                bundle = None
            try:
                m5_structure = analyze_structure(m5, cfg, as_of)
            except ValueError:
                m5_structure = None

        per_timeframe: dict[str, Any] = {}
        for timeframe in timeframes:
            candles = market.get((symbol, timeframe), ())
            per_timeframe[timeframe.value] = build_chart_series(
                symbol,
                timeframe,
                candles,
                bundle=bundle,
                m5_structure=m5_structure,
                trade=latest.get(symbol),
                config=cfg,
            )
        series[symbol] = per_timeframe

    return {
        "generated_at": generated_at.isoformat(timespec="seconds"),
        "default": _select_default(trade_list, symbols, timeframes),
        "symbols": list(symbols),
        "timeframes": [timeframe.value for timeframe in timeframes],
        "strategyTimeframes": [
            timeframe.value for timeframe in STRATEGY_TIMEFRAMES
        ],
        "barCounts": {
            timeframe.value: CHART_BAR_COUNTS.get(timeframe, 0)
            for timeframe in timeframes
        },
        "cache": cache_info or {},
        "layers": layer_config(),
        "series": series,
    }


def _cache_is_stale(
    candles: Sequence[Candle], timeframe: Timeframe, now: datetime
) -> bool:
    if not candles:
        return True
    latest = candles[-1]
    return latest.open_time + timeframe.duration * STALE_PERIODS < now


def _default_adapter():
    from aeigis.forward.live import build_adapter

    return build_adapter(Venue.DERIV)


def _call_with_timeout(fn: Any, timeout: Optional[float]) -> Any:
    """Run one blocking adapter call with an optional hard timeout."""
    if timeout is None:
        return fn()
    limit = float(timeout)
    if limit <= 0:
        raise TimeoutError("candle fetch timed out")
    result: dict[str, Any] = {}

    def runner() -> None:
        try:
            result["value"] = fn()
        except Exception as exc:  # noqa: BLE001 - re-raised in the caller
            result["error"] = exc

    thread = threading.Thread(target=runner, daemon=True)
    thread.start()
    thread.join(limit)
    if thread.is_alive():
        raise TimeoutError(f"candle fetch timed out after {limit:.1f}s")
    if "error" in result:
        raise result["error"]
    return result.get("value")


def _collect_market_candles(
    cache_path: str | Path,
    *,
    symbols: Sequence[str],
    timeframes: Sequence[Timeframe],
    adapter: Any = None,
    fetch: bool = False,
    now: Optional[datetime] = None,
    timeout: Optional[float] = None,
    build_adapter: bool = True,
) -> tuple[dict[tuple[str, Timeframe], tuple[Candle, ...]], dict[str, Any]]:
    """Read cached candles and optionally refresh stale series from Deriv.

    Cached rows are always returned, even when they are stale. When ``fetch``
    is true each stale or missing series is retried, bounded by the optional
    total ``timeout``. Any adapter failure is recorded and never fatal so the
    dashboard keeps rendering from the local cache.
    """
    current = now or now_utc()
    path = Path(cache_path).expanduser()
    store = MarketDataStore(str(path))
    market: dict[tuple[str, Timeframe], tuple[Candle, ...]] = {}
    info: dict[str, Any] = {
        "path": str(path),
        "fetched": 0,
        "reused": 0,
        "stale": [],
        "errors": [],
    }
    adapter_blocked = False
    deadline = None if timeout is None else time.monotonic() + float(timeout)
    try:
        for symbol in symbols:
            for timeframe in timeframes:
                count = CHART_BAR_COUNTS.get(timeframe, 300)
                cached = store.get_candles(
                    symbol,
                    timeframe,
                    venue=Venue.DERIV,
                    closed_only=True,
                )[-count:]
                stale = _cache_is_stale(cached, timeframe, current)
                if stale:
                    info["stale"].append(f"{symbol} {timeframe.value}")
                if fetch and stale:
                    if adapter is None and build_adapter and not adapter_blocked:
                        try:
                            adapter = _default_adapter()
                        except Exception as exc:  # noqa: BLE001 - reported, never fatal
                            adapter_blocked = True
                            info["errors"].append(
                                f"{symbol} {timeframe.value}: {exc}"
                            )
                    if adapter is not None:
                        try:
                            remaining = None
                            if deadline is not None:
                                remaining = deadline - time.monotonic()
                                if remaining <= 0:
                                    raise TimeoutError(
                                        "candle fetch timed out"
                                    )
                            fresh = _call_with_timeout(
                                lambda: adapter.get_candles(
                                    symbol,
                                    timeframe,
                                    count=count,
                                    include_forming=False,
                                ),
                                remaining,
                            )
                            fresh = [
                                candle
                                for candle in (fresh or ())
                                if candle.is_closed
                                and candle.timeframe is timeframe
                            ]
                            if fresh:
                                store.upsert_candles(fresh)
                                cached = store.get_candles(
                                    symbol,
                                    timeframe,
                                    venue=Venue.DERIV,
                                    closed_only=True,
                                )[-count:]
                                info["fetched"] += 1
                                label = f"{symbol} {timeframe.value}"
                                if label in info["stale"] and not _cache_is_stale(
                                    cached, timeframe, current
                                ):
                                    info["stale"].remove(label)
                            else:
                                info["errors"].append(
                                    f"{symbol} {timeframe.value}: no closed candles"
                                )
                        except Exception as exc:  # noqa: BLE001 - offline fallback
                            info["errors"].append(
                                f"{symbol} {timeframe.value}: {exc}"
                            )
                if cached:
                    market[(symbol, timeframe)] = tuple(cached)
                    info["reused"] += 1
    finally:
        store.close()
    return market, info


def read_market_candles(
    cache_path: str | Path,
    *,
    symbols: Sequence[str] = DEFAULT_CHART_SYMBOLS,
    timeframes: Sequence[Timeframe] = CHART_TIMEFRAMES,
    now: Optional[datetime] = None,
) -> tuple[dict[tuple[str, Timeframe], tuple[Candle, ...]], dict[str, Any]]:
    """Return cached candles immediately, with no network access."""
    return _collect_market_candles(
        cache_path,
        symbols=symbols,
        timeframes=timeframes,
        now=now,
        fetch=False,
    )


def fetch_market_candles(
    cache_path: str | Path,
    *,
    symbols: Sequence[str] = DEFAULT_CHART_SYMBOLS,
    timeframes: Sequence[Timeframe] = CHART_TIMEFRAMES,
    adapter: Any = None,
    now: Optional[datetime] = None,
    timeout: Optional[float] = None,
    build_adapter: bool = True,
) -> tuple[dict[tuple[str, Timeframe], tuple[Candle, ...]], dict[str, Any]]:
    """Refresh stale or missing candles and persist them in the cache."""
    return _collect_market_candles(
        cache_path,
        symbols=symbols,
        timeframes=timeframes,
        adapter=adapter,
        fetch=True,
        now=now,
        timeout=timeout,
        build_adapter=build_adapter,
    )


def load_market_candles(
    cache_path: str | Path,
    *,
    symbols: Sequence[str] = DEFAULT_CHART_SYMBOLS,
    timeframes: Sequence[Timeframe] = CHART_TIMEFRAMES,
    adapter: Any = None,
    fetch: bool = True,
    now: Optional[datetime] = None,
    timeout: Optional[float] = None,
) -> tuple[dict[tuple[str, Timeframe], tuple[Candle, ...]], dict[str, Any]]:
    """Reuse cached closed candles and refresh stale series from Deriv.

    The cache is a separate SQLite database using the production
    ``MarketDataStore`` schema. If the network is unavailable the cached
    candles are returned unchanged so the dashboard still renders offline.
    """
    return _collect_market_candles(
        cache_path,
        symbols=symbols,
        timeframes=timeframes,
        adapter=adapter,
        fetch=fetch,
        now=now,
        timeout=timeout,
    )


def default_cache_path(db_path: str | Path) -> Path:
    """Place the chart cache beside the journal, never inside it."""
    path = Path(db_path).expanduser()
    return path.with_name("aeigis_chart_cache.db")


def build_charts_for_dashboard(
    data: dict[str, Any],
    *,
    cache_path: str | Path,
    adapter: Any = None,
    fetch: bool = True,
    now: Optional[datetime] = None,
) -> dict[str, Any]:
    """Attach a live SMC chart payload to a loaded dashboard dictionary."""
    symbols = list(DEFAULT_CHART_SYMBOLS)
    trades = list(data.get("trades") or ())
    market, cache_info = load_market_candles(
        cache_path,
        symbols=symbols,
        adapter=adapter,
        fetch=fetch,
        now=now,
    )
    return build_chart_payload(
        market,
        symbols=symbols,
        trades=trades,
        cache_info=cache_info,
        now=now,
    )
