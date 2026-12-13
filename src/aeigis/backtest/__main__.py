"""Command line entry point for the TCR backtest.

Example::

    python -m aeigis.backtest --tcr --days 21

The command fetches recent closed Deriv candles for the TCR watchlist, runs
the production SMC + TCR + risk pipeline and reports trades, win rate, profit
factor, average R, net P&L, maximum drawdown and per-symbol results. No order
is ever placed.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Optional, Sequence

from aeigis.backtest.tcr_runner import (
    DEFAULT_ANALYSIS_BARS,
    DEFAULT_DAYS,
    TCR_SYMBOLS,
    format_tcr_summary,
    run_live_tcr_backtest,
)
from aeigis.forward.live import AdapterNotConfigured


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeigis-backtest",
        description=(
            "Run the TCR (Trend Continuation and Reversal) backtest on recent "
            "Deriv candles. Read-only; no orders are placed."
        ),
    )
    parser.add_argument(
        "--tcr",
        action="store_true",
        help="Use the TCR preset (this is also the default strategy).",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        help=f"Recent calendar days to report (default {DEFAULT_DAYS}).",
    )
    parser.add_argument(
        "--symbol",
        action="append",
        default=None,
        metavar="X",
        help="Deriv symbol (repeatable, comma separated). Default TCR watchlist.",
    )
    parser.add_argument(
        "--balance",
        default="10000",
        help="Paper starting balance (default 10000).",
    )
    parser.add_argument(
        "--preset",
        choices=(
            "tcr",
            "tcr_tuned",
            "baseline",
            "tradeable",
            "tradeable_quality",
            "legacy",
        ),
        default="tcr",
        help="Strategy preset (default tcr).",
    )
    parser.add_argument(
        "--step",
        type=int,
        default=1,
        help=(
            "Evaluate new setups every N M5 closes (default 1). Exits still "
            "resolve on every close."
        ),
    )
    parser.add_argument(
        "--warmup-days",
        type=int,
        default=5,
        help="Extra history kept before the report window (default 5 days).",
    )
    parser.add_argument(
        "--progress-every",
        type=int,
        default=50,
        help="Print a progress line every N decision moments (default 50).",
    )
    parser.add_argument(
        "--analysis-bars",
        type=int,
        default=DEFAULT_ANALYSIS_BARS,
        help=(
            "Trailing M5 bars passed to each analyze call (default "
            f"{DEFAULT_ANALYSIS_BARS}); keeps long replays linear."
        ),
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit the full JSON summary instead of the text table.",
    )
    parser.add_argument(
        "--report-dir",
        default=None,
        help="Optional directory to write the JSON summary.",
    )
    return parser


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def _symbols(args: argparse.Namespace) -> tuple[str, ...]:
    if not args.symbol:
        return TCR_SYMBOLS
    values: list[str] = []
    for raw in args.symbol:
        for part in str(raw).split(","):
            text = part.strip()
            if text and text not in values:
                values.append(text)
    return tuple(values) or TCR_SYMBOLS


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.days <= 0:
        print("--days must be > 0", file=sys.stderr)
        return 2
    if args.step <= 0:
        print("--step must be > 0", file=sys.stderr)
        return 2
    if args.warmup_days < 0:
        print("--warmup-days must be >= 0", file=sys.stderr)
        return 2
    if args.progress_every <= 0:
        print("--progress-every must be > 0", file=sys.stderr)
        return 2
    if args.analysis_bars <= 0:
        print("--analysis-bars must be > 0", file=sys.stderr)
        return 2
    balance = Decimal(str(args.balance))
    if balance <= 0:
        print("--balance must be > 0", file=sys.stderr)
        return 2

    def _progress(done: int, total: int, moment: datetime) -> None:
        pct = (done / total * 100) if total else 100.0
        print(
            f"progress {done}/{total} ({pct:.1f}%) at "
            f"{moment.isoformat(timespec='minutes')}",
            file=sys.stderr,
            flush=True,
        )

    try:
        _dataset, result, summary = run_live_tcr_backtest(
            days=args.days,
            symbols=_symbols(args),
            balance=balance,
            preset=args.preset,
            step=args.step,
            warmup_days=args.warmup_days,
            analysis_bars=args.analysis_bars,
            progress=_progress,
            progress_every=args.progress_every,
        )
    except AdapterNotConfigured as exc:
        print(
            f"Deriv adapter unavailable ({exc}); set DERIV_API_TOKEN and "
            "DERIV_APP_ID in .env",
            file=sys.stderr,
        )
        return 2
    except Exception as exc:  # noqa: BLE001 - clean CLI error
        print(f"backtest failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    summary["config_hash"] = result.config_hash
    summary["initial_balance"] = str(result.initial_balance)
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True, default=str))
    else:
        print(format_tcr_summary(summary))

    if args.report_dir:
        directory = Path(args.report_dir)
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = directory / f"tcr_backtest_{stamp}.json"
        path.write_text(
            json.dumps(summary, indent=2, sort_keys=True, default=str) + "\n",
            encoding="utf-8",
        )
        if not args.json:
            print(f"\nwrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
