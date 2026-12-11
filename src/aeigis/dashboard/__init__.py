"""Read only forward journal dashboard (Phase 9).

The package is standard library only. It reads the SQLite forward journal and
report JSON files, then writes one self contained HTML file. It never places
orders and never writes to the journal.
"""
from aeigis.dashboard.data import (
    compute_breakdowns,
    compute_metrics,
    load_dashboard_data,
    resolve_db_path,
    select_report,
)
from aeigis.dashboard.render import generate_dashboard, render_dashboard

__all__ = [
    "compute_breakdowns",
    "compute_metrics",
    "generate_dashboard",
    "load_dashboard_data",
    "render_dashboard",
    "resolve_db_path",
    "select_report",
]
