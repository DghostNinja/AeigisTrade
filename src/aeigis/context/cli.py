"""Command line entry point for the market-context collector."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
from typing import Optional, Sequence

from aeigis.config.settings import load_settings
from aeigis.context.service import collect_context


def default_db_path(explicit: Optional[str] = None) -> str:
    if explicit:
        return explicit
    env = os.environ.get("AEIGIS_CONTEXT_DB") or os.environ.get("AEIGIS_DB_PATH")
    if env:
        return env
    paper = Path("data/paper3d.db")
    if paper.exists():
        return str(paper)
    return "data/aeigis_research.db"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeigis-context",
        description="Fetch the economic calendar and crypto heatmap into SQLite.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    collect = sub.add_parser(
        "collect",
        help="Fetch live context, store it and optionally regenerate the dashboard.",
    )
    collect.add_argument(
        "--db",
        default=None,
        help="SQLite target. Default: AEIGIS_CONTEXT_DB, AEIGIS_DB_PATH or data/paper3d.db.",
    )
    collect.add_argument(
        "--out",
        default="dashboard.html",
        help="Dashboard HTML output (default: dashboard.html).",
    )
    collect.add_argument(
        "--index",
        default=None,
        help="Optional second HTML output, for example /tmp/aeigis_preview/index.html.",
    )
    collect.add_argument(
        "--reports",
        default="reports",
        help="Report JSON directory for the dashboard (default: reports).",
    )
    collect.add_argument(
        "--session",
        default=None,
        help="Optional forward session id for the dashboard.",
    )
    collect.add_argument(
        "--no-dashboard",
        action="store_true",
        help="Only collect and store; do not regenerate the dashboard.",
    )
    return parser


def _write_dashboard(
    db_path: str,
    out: str,
    *,
    reports: str,
    session: Optional[str],
) -> list[Path]:
    from aeigis.dashboard.data import load_dashboard_data
    from aeigis.dashboard.render import generate_dashboard

    settings = load_settings()
    data = load_dashboard_data(
        db_path,
        reports_dir=reports,
        session_id=session,
        context_db=db_path,
        news_currencies=settings.news_currencies,
        heatmap_vs=settings.coingecko_vs,
    )
    from aeigis.dashboard.charts import (
        build_charts_for_dashboard,
        default_cache_path,
    )

    data["charts"] = build_charts_for_dashboard(
        data,
        cache_path=default_cache_path(db_path),
    )
    return [generate_dashboard(data, out)]


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "collect":
        return 2
    db_path = default_db_path(args.db)
    result = collect_context(db_path)
    print(f"Context DB {result.db_path}")
    print(
        f"News events fetched {result.news_fetched}, stored {result.news_stored}, "
        f"total cached {result.news_total}"
    )
    print(
        f"Coins fetched {result.coins_fetched}, stored {result.coins_stored}, "
        f"total cached {result.coin_total}"
    )
    if result.sources_ok:
        print("Sources ok: " + ", ".join(result.sources_ok))
    for note in result.notes:
        print(f"Note: {note}")
    written: list[Path] = []
    if not args.no_dashboard:
        written.extend(
            _write_dashboard(
                db_path,
                args.out,
                reports=args.reports,
                session=args.session,
            )
        )
        if args.index:
            written.extend(
                _write_dashboard(
                    db_path,
                    args.index,
                    reports=args.reports,
                    session=args.session,
                )
            )
    for path in written:
        print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
