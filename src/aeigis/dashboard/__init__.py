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
from aeigis.dashboard.evidence import (
    DEFAULT_EVIDENCE_DB,
    load_evidence_data,
    resolve_evidence_db_path,
)
from aeigis.dashboard.data import (
    build_tcr_panel,
    compute_breakdowns,
    compute_metrics,
    is_tcr_report,
    load_dashboard_data,
    load_newest_tcr_report,
    load_tcr_reports,
    resolve_db_path,
    select_report,
)
from aeigis.dashboard.render import generate_dashboard, render_dashboard

__all__ = [
    "CHART_BAR_COUNTS",
    "DEFAULT_EVIDENCE_DB",
    "load_evidence_data",
    "resolve_evidence_db_path",
    "CHART_LAYERS",
    "CHART_TIMEFRAMES",
    "DEFAULT_CHART_SYMBOLS",
    "STRATEGY_TIMEFRAMES",
    "DEFAULT_LAYER_STATE",
    "build_chart_bars",
    "build_chart_payload",
    "build_charts_for_dashboard",
    "build_tcr_panel",
    "compute_breakdowns",
    "declutter_overlays",
    "compute_metrics",
    "default_cache_path",
    "fetch_market_candles",
    "generate_dashboard",
    "is_tcr_report",
    "layer_config",
    "load_dashboard_data",
    "load_market_candles",
    "load_newest_tcr_report",
    "load_tcr_reports",
    "overlays_from_annotations",
    "overlays_from_bundle",
    "read_market_candles",
    "render_dashboard",
    "resolve_db_path",
    "single_timeframe_overlays",
    "select_report",
]
