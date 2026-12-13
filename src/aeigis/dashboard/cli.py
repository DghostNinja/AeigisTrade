"""Command line entry point for the read only dashboard generator."""
from __future__ import annotations

import argparse
from pathlib import Path
from typing import Optional, Sequence

from aeigis.dashboard.data import load_dashboard_data
from aeigis.dashboard.render import generate_dashboard


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeigis-dashboard",
        description="Build one read only dashboard.html from the local journal.",
    )
    parser.add_argument(
        "--db",
        default=None,
        help="SQLite forward journal. Default: data/paper3d.db if present, else AEIGIS_DB_PATH.",
    )
    parser.add_argument(
        "--out",
        default="dashboard.html",
        help="Output HTML path (default: dashboard.html).",
    )
    parser.add_argument(
        "--reports",
        default="reports",
        help="Directory holding report JSON files (default: reports).",
    )
    parser.add_argument(
        "--session",
        default=None,
        help="Optional session id. Default: newest session in the journal.",
    )
    parser.add_argument(
        "--context-db",
        default=None,
        help="SQLite holding context tables. Default: the journal database.",
    )
    parser.add_argument(
        "--evidence-db",
        default=None,
        help=(
            "SQLite evidence ledger. Default: AEIGIS_EVIDENCE_DB or "
            "data/evidence.db."
        ),
    )
    parser.add_argument(
        "--fetch",
        action="store_true",
        help="Fetch the live calendar and crypto heatmap before rendering.",
    )
    parser.add_argument(
        "--chart-cache",
        default=None,
        help="SQLite candle cache. Default: aeigis_chart_cache.db beside --db.",
    )
    parser.add_argument(
        "--no-charts",
        action="store_true",
        help="Skip candlestick charts and SMC overlays.",
    )
    parser.add_argument(
        "--no-chart-fetch",
        action="store_true",
        help="Use cached candles only; do not refresh stale series from Deriv.",
    )
    parser.add_argument(
        "--serve",
        action="store_true",
        help="Serve the live dashboard and JSON endpoints instead of writing HTML.",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Server bind host (default: 127.0.0.1).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Server port (default: 8765).",
    )
    parser.add_argument(
        "--cache-ttl",
        type=float,
        default=25.0,
        help="Seconds to cache live API source reads (default: 25).",
    )
    parser.add_argument(
        "--no-cache-warm",
        action="store_true",
        help="Do not prefetch chart candles in the background.",
    )
    parser.add_argument(
        "--cold-fetch-timeout",
        type=float,
        default=5.0,
        help="Seconds to wait for a cold chart fetch (default: 5).",
    )
    parser.add_argument(
        "--refresh-timeout",
        type=float,
        default=30.0,
        help="Seconds allowed for a background chart refresh (default: 30).",
    )
    parser.add_argument(
        "--warm-interval",
        type=float,
        default=120.0,
        help="Seconds between background cache warm passes (default: 120).",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    from aeigis.dashboard.data import resolve_db_path

    if args.serve:
        from aeigis.dashboard.server import DashboardServer

        server = DashboardServer(
            args.db,
            reports_dir=args.reports,
            context_db=args.context_db,
            evidence_db=args.evidence_db,
            session_id=args.session,
            chart_cache=args.chart_cache,
            host=args.host,
            port=args.port,
            cache_ttl=args.cache_ttl,
            fetch_charts=not args.no_chart_fetch,
            cold_fetch_timeout=args.cold_fetch_timeout,
            refresh_timeout=args.refresh_timeout,
            warm_cache=False if args.no_cache_warm else None,
            warm_interval=args.warm_interval,
        )
        server.serve_forever()
        return 0

    if args.fetch:
        from aeigis.context.service import collect_context

        context_path = args.context_db or str(resolve_db_path(args.db))
        result = collect_context(context_path)
        print(
            f"Fetched {result.news_fetched} events and {result.coins_fetched} "
            f"coins into {result.db_path}"
        )
        for note in result.notes:
            print(f"Note: {note}")
    data = load_dashboard_data(
        args.db,
        reports_dir=args.reports,
        session_id=args.session,
        context_db=args.context_db,
        evidence_db=args.evidence_db,
    )
    if not args.no_charts:
        from aeigis.dashboard.charts import (
            build_charts_for_dashboard,
            default_cache_path,
        )

        db_path = args.context_db or str(resolve_db_path(args.db))
        cache_path = args.chart_cache or str(default_cache_path(db_path))
        payload = build_charts_for_dashboard(
            data,
            cache_path=cache_path,
            fetch=not args.no_chart_fetch,
        )
        data["charts"] = payload
        cache = payload.get("cache") or {}
        print(
            f"Charts: fetched {cache.get('fetched', 0)} series, "
            f"reused {cache.get('reused', 0)} from {cache_path}"
        )
        for note in cache.get("errors") or []:
            print(f"Note: {note}")
    path = generate_dashboard(data, args.out)
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
