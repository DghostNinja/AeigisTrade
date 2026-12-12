"""Read only forward journal dashboard (Phase 9).

It reads the SQLite forward journal, report JSON files and closed candles from
the Deriv adapter or the local candle cache, then writes one self contained HTML
file. It never places orders and never writes to the journal.
"""
from aeigis.dashboard.charts import (
    CHART_BAR_COUNTS,
    CHART_LAYERS,
    CHART_TIMEFRAMES,
    DEFAULT_CHART_SYMBOLS,
    STRATEGY_TIMEFRAMES,
    DEFAULT_LAYER_STATE,
    build_chart_bars,
    build_chart_payload,
    build_charts_for_dashboard,
    declutter_overlays,
    default_cache_path,
    fetch_market_candles,
    layer_config,
    load_market_candles,
    overlays_from_annotations,
    overlays_from_bundle,
    read_market_candles,
    single_timeframe_overlays,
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
    "CHART_LAYERS",
    "CHART_TIMEFRAMES",
    "DEFAULT_CHART_SYMBOLS",
    "STRATEGY_TIMEFRAMES",
    "DEFAULT_LAYER_STATE",
    "build_chart_bars",
    "build_chart_payload",
    "build_charts_for_dashboard",
    "compute_breakdowns",
    "declutter_overlays",
    "compute_metrics",
    "default_cache_path",
    "fetch_market_candles",
    "generate_dashboard",
    "layer_config",
    "load_dashboard_data",
    "load_market_candles",
    "overlays_from_annotations",
    "overlays_from_bundle",
    "read_market_candles",
    "render_dashboard",
    "resolve_db_path",
    "single_timeframe_overlays",
    "select_report",
]
