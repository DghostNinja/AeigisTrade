"""Command line entry point for the analyst watchlist monitor."""
from __future__ import annotations

import argparse
import logging
import sys
import time
from typing import Optional, Sequence

from aeigis.analyst.config import AnalystConfig, load_analyst_config
from aeigis.analyst.monitor import AnalystMonitor, MonitorResult, build_deriv_adapter
from aeigis.analyst.notify import (
    DryRunNotifier,
    Notifier,
    NullNotifier,
    TelegramNotifier,
)
from aeigis.backtest.config import PRESET_NAMES


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="aeigis-analyst",
        description=(
            "Run deterministic SMC analysis on live Deriv candles and deliver "
            "risk-approved trade plans. Research/paper only, no execution."
        ),
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run one analysis cycle and exit (the default).",
    )
    parser.add_argument(
        "--interval",
        type=int,
        default=None,
        metavar="N",
        help="Run continuously with N seconds between cycles.",
    )
    parser.add_argument(
        "--symbol",
        action="append",
        default=None,
        metavar="X",
        help=(
            "Restrict to a Deriv symbol (repeatable, comma separated). "
            "Symbols outside the watchlist are monitored for this run."
        ),
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print the formatted message instead of sending it.",
    )
    parser.add_argument(
        "--no-send",
        action="store_true",
        help="Analyze and journal but do not deliver notifications.",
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
        default=None,
        help=(
            "Strategy preset (default: tradeable, the config that was measured "
            "on 180 days; env AEIGIS_SMC_PRESET overrides)."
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
            if text:
                values.append(text)
    return values or None


def _build_notifier(
    config: AnalystConfig, args: argparse.Namespace
) -> Optional[Notifier]:
    if args.dry_run:
        return DryRunNotifier()
    if args.no_send:
        return NullNotifier()
    notifier = TelegramNotifier(
        config.telegram_bot_token,
        config.telegram_chat_id,
        timeout_seconds=config.telegram_timeout_seconds,
    )
    if not notifier.configured:
        return None
    return notifier


def _run_once(
    monitor: AnalystMonitor, symbols: Optional[Sequence[str]]
) -> list[MonitorResult]:
    results = monitor.run_once(symbols)
    for result in results:
        if result.plan is not None:
            plan = result.plan
            summary = (
                f"{result.symbol} {plan.direction_label} "
                f"entry={plan.entry} sl={plan.stop_loss} tp={plan.take_profit} "
                f"size={plan.size}"
            )
        else:
            summary = result.detail
        logging.getLogger("aeigis.analyst").info(
            "%s: %s %s", result.symbol, result.status, summary
        )
    return results


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stderr,
    )
    logger = logging.getLogger("aeigis.analyst")
    try:
        config = load_analyst_config()
    except ValueError as exc:
        logger.error("invalid analyst configuration: %s", exc)
        return 2
    if args.interval is not None:
        if args.interval <= 0:
            logger.error("--interval must be > 0")
            return 2
        config = config.with_interval(args.interval)
    if args.ignore_market_gate:
        config = config.with_market_gate_ignored(True)
    if args.preset is not None:
        config = config.with_preset(args.preset)

    notifier = _build_notifier(config, args)
    if notifier is None:
        logger.error(
            "Telegram is not configured; set TELEGRAM_BOT_TOKEN and "
            "TELEGRAM_CHAT_ID, or use --dry-run / --no-send"
        )
        return 2

    try:
        adapter = build_deriv_adapter(config)
    except Exception as exc:  # noqa: BLE001 - configuration error at startup
        logger.error(
            "Deriv adapter unavailable (%s); set DERIV_API_TOKEN and "
            "DERIV_APP_ID",
            type(exc).__name__,
        )
        return 2

    monitor = AnalystMonitor(config, adapter=adapter, notifier=notifier)
    symbols = _symbols_from_args(args)
    interval = args.interval
    if interval is None or args.once:
        _run_once(monitor, symbols)
        return 0

    logger.info(
        "analyst monitor started: %d symbol(s), interval %ss",
        len(config.watchlist),
        interval,
    )
    try:
        while True:
            _run_once(monitor, symbols)
            time.sleep(interval)
    except KeyboardInterrupt:
        logger.info("analyst monitor stopped")
        return 0
