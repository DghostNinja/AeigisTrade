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
        "--fetch",
        action="store_true",
        help="Fetch the live calendar and crypto heatmap before rendering.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    from aeigis.dashboard.data import resolve_db_path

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
    )
    path = generate_dashboard(data, args.out)
    print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
