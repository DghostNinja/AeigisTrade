"""Structured chart annotations with optional, guarded matplotlib rendering.

The engine never imports matplotlib. ``render_png`` performs the import lazily
and raises ``OptionalDependencyError`` when plotting is unavailable, so analysis
and determinism keep working in a headless/minimal installation.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.contracts.enums import Timeframe
from aeigis.contracts.market import Candle
from aeigis.smc.enums import Direction, OBStatus
from aeigis.smc.models import AnalysisBundle


class OptionalDependencyError(RuntimeError):
    """Raised when an optional rendering dependency is not installed."""


@dataclass(frozen=True)
class PriceZone:
    label: str
    low: Decimal
    high: Decimal
    start: datetime
    end: datetime
    kind: str
    color: str


@dataclass(frozen=True)
class PriceMarker:
    label: str
    time: datetime
    price: Decimal
    kind: str
    color: str


@dataclass(frozen=True)
class ChartAnnotations:
    symbol: str
    timeframe: Timeframe
    as_of: datetime
    zones: tuple[PriceZone, ...]
    markers: tuple[PriceMarker, ...]


_BULL = "#1f9d55"
_BEAR = "#d64545"
_NEUTRAL = "#6b7280"


def _ob_color(bundle: AnalysisBundle, direction: Direction, status: OBStatus) -> str:
    base = _BULL if direction is Direction.BULLISH else _BEAR
    return base if status is not OBStatus.INVALIDATED else _NEUTRAL


def build_annotations(bundle: AnalysisBundle) -> ChartAnnotations:
    zones: list[PriceZone] = []
    markers: list[PriceMarker] = []

    for ob in bundle.order_blocks:
        zones.append(
            PriceZone(
                label=f"{ob.ob_id} ({ob.status.value})",
                low=ob.low,
                high=ob.high,
                start=ob.formed_time,
                end=bundle.as_of,
                kind="ORDER_BLOCK",
                color=_ob_color(bundle, ob.direction, ob.status),
            )
        )

    for gap in bundle.fair_value_gaps:
        if gap.filled:
            continue
        zones.append(
            PriceZone(
                label=f"{gap.fvg_id} (FVG)",
                low=gap.lower,
                high=gap.upper,
                start=gap.formed_time,
                end=bundle.as_of,
                kind="FVG",
                color=_BULL if gap.direction is Direction.BULLISH else _BEAR,
            )
        )

    equilibrium = bundle.bias.premium_discount.equilibrium
    markers.append(
        PriceMarker(
            label=f"H4 equilibrium ({bundle.bias.premium_discount.zone.value})",
            time=bundle.as_of,
            price=equilibrium,
            kind="EQUILIBRIUM",
            color=_NEUTRAL,
        )
    )

    for event in bundle.structure.events:
        markers.append(
            PriceMarker(
                label=f"{event.kind.value} {event.direction.value}",
                time=event.break_time,
                price=event.break_close,
                kind=event.kind.value,
                color=_BULL if event.direction is Direction.BULLISH else _BEAR,
            )
        )

    if bundle.setup is not None:
        markers.append(
            PriceMarker(
                label=f"SETUP {bundle.setup.direction.value}",
                time=bundle.setup.bos_break_time,
                price=bundle.setup.bos_break_close,
                kind="SETUP",
                color=_BULL if bundle.setup.direction is Direction.BULLISH else _BEAR,
            )
        )

    if bundle.confirmation is not None and bundle.confirmation.zone_touch_time:
        markers.append(
            PriceMarker(
                label="M5 zone touch",
                time=bundle.confirmation.zone_touch_time,
                price=bundle.setup.ob_low if bundle.setup else Decimal("0"),
                kind="ZONE_TOUCH",
                color=_NEUTRAL,
            )
        )

    return ChartAnnotations(
        symbol=bundle.symbol,
        timeframe=bundle.structure.timeframe,
        as_of=bundle.as_of,
        zones=tuple(zones),
        markers=tuple(markers),
    )


def render_png(
    annotations: ChartAnnotations,
    candles: Sequence[Candle],
    path: str | os.PathLike[str],
    *,
    title: Optional[str] = None,
) -> str:
    """Render annotations + close line to a PNG. Matplotlib is optional."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.dates as mdates
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise OptionalDependencyError(
            "matplotlib is required for PNG rendering; install it explicitly"
        ) from exc

    ordered = sorted(candles, key=lambda c: c.open_time)
    if not ordered:
        raise ValueError("cannot render annotations without candles")

    fig, ax = plt.subplots(figsize=(12, 6))
    times = [mdates.date2num(c.open_time) for c in ordered]
    closes = [float(c.close) for c in ordered]
    ax.plot(times, closes, color="#111827", linewidth=1.0, label="close")

    span_start = times[0]
    span_width = times[-1] - times[0] or 1.0
    for zone in annotations.zones:
        xmin = (mdates.date2num(zone.start) - span_start) / span_width
        xmax = (mdates.date2num(zone.end) - span_start) / span_width
        ax.axhspan(
            float(zone.low),
            float(zone.high),
            xmin=max(0.0, min(1.0, xmin)),
            xmax=max(0.0, min(1.0, xmax)),
            color=zone.color,
            alpha=0.18,
            label=zone.label,
        )

    for marker in annotations.markers:
        ax.scatter(
            mdates.date2num(marker.time),
            float(marker.price),
            color=marker.color,
            s=24,
            zorder=5,
        )
        ax.annotate(
            marker.label,
            (mdates.date2num(marker.time), float(marker.price)),
            fontsize=7,
            xytext=(4, 4),
            textcoords="offset points",
        )

    ax.set_title(title or f"{annotations.symbol} {annotations.timeframe.value} SMC")
    ax.set_xlabel("UTC")
    ax.set_ylabel("price")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d %H:%M"))
    fig.autofmt_xdate()
    fig.tight_layout()
    output = os.fspath(path)
    fig.savefig(output, dpi=120)
    plt.close(fig)
    return output
