"""Command line entry point for the continuous forward PAPER accumulator."""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from decimal import Decimal
from typing import Optional, Sequence

from aeigis.backtest.config import PRESET_NAMES
from aeigis.contracts.enums import Venue
from aeigis.evidence.recorder import (
    DEFAULT_DB_PATH,
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_PAPER_MIN_VOLUME,
    DEFAULT_WATCHLIST,
    EvidenceRecorder,
)
from aeigis.evidence.report import build_report, format_report
from aeigis.evidence.store import EvidenceStore
from aeigis.forward.live import AdapterNotConfigured, build_adapter


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeigis-evidence",
        description=(
            "Continuously scan a Deriv watchlist with the production SMC + risk "
            "pipeline, record every evaluation, track PAPER trades forward and "
            "report a real track record. No orders are ever placed."
        ),
    )
    parser.add_argument(
        "--interval",
        type=int,
        nargs="?",
        const=DEFAULT_INTERVAL_SECONDS,
        default=None,
        metavar="N",
        help=(
            "Loop continuously with N seconds between cycles "
            f"(default when bare: {DEFAULT_INTERVAL_SECONDS})."
        ),
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run exactly one scan cycle and exit.",
    )
    parser.add_argument(
        "--report",
        action="store_true",
        help="Print the accumulated evidence report and exit.",
    )
    parser.add_argument(
        "--symbol",
        action="append",
        default=None,
        metavar="X",
        help="Restrict to a symbol (repeatable, comma separated).",
    )
    parser.add_argument(
        "--watchlist",
        default=None,
        help=(
            "Comma-separated default watchlist (overrides "
            "AEIGIS_EVIDENCE_WATCHLIST)."
        ),
    )
    parser.add_argument(
        "--db",
        default=DEFAULT_DB_PATH,
        help=f"SQLite evidence database (default {DEFAULT_DB_PATH}).",
    )
    parser.add_argument(
        "--balance",
        default="10000",
        help="Paper starting balance.",
    )
    parser.add_argument(
        "--paper-min-volume",
        default=str(DEFAULT_PAPER_MIN_VOLUME),
        help="Simulation-only minimum volume override for paper fills.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="With --report, emit JSON instead of a text table.",
    )
    parser.add_argument(
        "--ignore-market-gate",
        action="store_true",
        help=(
            "Force the market-hours and freshness gate OFF (manual or "
            "backtest experiments only; default is gate enforced)."
        ),
    )
    parser.add_argument(
        "--preset",
        choices=PRESET_NAMES,
        default="tradeable_tcr_hours",
        help=(
            "Strategy preset (default: tradeable_tcr_hours, the tradeable core on "
            "the playbook entry windows). Live evidence and live alerts share it."
        ),
    )
    return parser


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def _symbols_from_args(args: argparse.Namespace) -> Optional[list[str]]:
    if not args.symbol:
        return None
    values: list[str] = []
    for raw in args.symbol:
        for part in str(raw).split(","):
            text = part.strip()
            if text and text not in values:
                values.append(text)
    return values or None


def _watchlist(args: argparse.Namespace) -> tuple[str, ...]:
    raw = args.watchlist or os.getenv("AEIGIS_EVIDENCE_WATCHLIST")
    if not raw:
        return DEFAULT_WATCHLIST
    items = tuple(part.strip() for part in raw.split(",") if part.strip())
    return items or DEFAULT_WATCHLIST


def _print_results(results: Sequence) -> None:
    for result in results:
        detail = f" - {result.detail}" if result.detail else ""
        print(
            f"{result.symbol}: {result.status} "
            f"(evaluations={result.evaluations} opened={result.opened} "
            f"closed={result.closed}){detail}"
        )


def _run_once(recorder: EvidenceRecorder, symbols: Optional[Sequence[str]]) -> int:
    results = recorder.run_once(symbols)
    _print_results(results)
    counts = recorder.store.counts()
    print(
        "evidence totals: evaluations={evaluations} paper_trades={paper_trades} "
        "open={open_trades} closed={closed_trades}".format(**counts)
    )
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    initial_balance = Decimal(str(args.balance))
    if initial_balance <= 0:
        print("--balance must be > 0", file=sys.stderr)
        return 2

    if args.report:
        with EvidenceStore(args.db) as store:
            report = build_report(store, initial_balance=initial_balance)
        if args.json:
            print(json.dumps(report, indent=2, sort_keys=True, default=str))
        else:
            print(format_report(report))
        return 0

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    logger = logging.getLogger("aeigis.evidence")

    try:
        adapter = build_adapter(Venue.DERIV)
    except AdapterNotConfigured as exc:
        logger.error(
            "Deriv adapter unavailable (%s); set DERIV_API_TOKEN and DERIV_APP_ID",
            exc,
        )
        return 2
    except Exception as exc:  # noqa: BLE001 - configuration error at startup
        logger.error(
            "Deriv adapter unavailable (%s); set DERIV_API_TOKEN and DERIV_APP_ID",
            type(exc).__name__,
        )
        return 2

    paper_min_volume = (
        None
        if str(args.paper_min_volume).strip().lower() in {"", "none"}
        else Decimal(str(args.paper_min_volume))
    )

    with EvidenceStore(args.db) as store:
        recorder = EvidenceRecorder(
            adapter,
            store=store,
            watchlist=_watchlist(args),
            preset=args.preset,
            interval=args.interval or DEFAULT_INTERVAL_SECONDS,
            paper_min_volume=paper_min_volume,
            ignore_market_gate=args.ignore_market_gate,
        )
        symbols = _symbols_from_args(args)
        if args.interval is None or args.once:
            return _run_once(recorder, symbols)

        logger.info(
            "evidence accumulator started: %d symbol(s), interval %ss, db=%s",
            len(recorder.watchlist),
            args.interval,
            args.db,
        )
        try:
            while True:
                try:
                    _run_once(recorder, symbols)
                except Exception as exc:  # noqa: BLE001 - never crash the loop
                    logger.error(
                        "evidence cycle failed (%s); continuing",
                        type(exc).__name__,
                    )
                import time

                time.sleep(args.interval)
        except KeyboardInterrupt:
            logger.info("evidence accumulator stopped")
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
