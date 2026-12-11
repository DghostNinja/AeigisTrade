"""Read only forward journal dashboard (Phase 9).

It reads the SQLite forward journal, report JSON files and closed candles from
the Deriv adapter or the local candle cache, then writes one self contained HTML
file. It never places orders and never writes to the journal.
"""
from aeigis.dashboard.charts import (
    CHART_BAR_COUNTS,
    CHART_TIMEFRAMES,
    DEFAULT_CHART_SYMBOLS,
    build_chart_bars,
    build_chart_payload,
    build_charts_for_dashboard,
    default_cache_path,
    load_market_candles,
    overlays_from_annotations,
    overlays_from_bundle,
)
from aeigis.dashboard.data import (
    compute_breakdowns,
    compute_metrics,
    load_dashboard_data,
    resolve_db_path,
    select_report,
)
from aeigis.dashboard.render import generate_dashboard, render_dashboard

__all__ = [
    "CHART_BAR_COUNTS",
    "CHART_TIMEFRAMES",
    "DEFAULT_CHART_SYMBOLS",
    "build_chart_bars",
    "build_chart_payload",
    "build_charts_for_dashboard",
    "compute_breakdowns",
    "compute_metrics",
    "default_cache_path",
    "generate_dashboard",
    "load_dashboard_data",
    "load_market_candles",
    "overlays_from_annotations",
    "overlays_from_bundle",
    "render_dashboard",
    "resolve_db_path",
    "select_report",
]
