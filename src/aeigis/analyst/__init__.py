"""Analyst delivery layer: live SMC watchlist plans over Telegram (paper only).

This package is read-only with respect to markets. It fetches closed Deriv
candles, reuses the production SMC and risk engines, de-duplicates alerts,
journals the plan as a paper signal and sends a formatted Telegram message. It
has no order-execution path.
"""
from aeigis.analyst.config import (
    AnalystConfig,
    WatchItem,
    load_analyst_config,
    load_config,
    parse_watchlist,
)
from aeigis.analyst.dedupe import DedupeStore, SeenRecord, setup_key
from aeigis.analyst.format import format_message, format_plan_message
from aeigis.analyst.journal import AnalystJournal
from aeigis.analyst.monitor import (
    AnalystMonitor,
    MonitorResult,
    build_deriv_adapter,
    run_once,
)
from aeigis.analyst.notify import (
    DryRunNotifier,
    NotificationResult,
    Notifier,
    NullNotifier,
    TelegramNotifier,
    send_telegram,
)
from aeigis.analyst.plan import (
    TradePlan,
    build_news_note,
    build_plan,
    build_trade_plan,
    chart_url,
)

__all__ = [
    "AnalystConfig",
    "AnalystJournal",
    "AnalystMonitor",
    "DedupeStore",
    "DryRunNotifier",
    "MonitorResult",
    "NotificationResult",
    "Notifier",
    "NullNotifier",
    "SeenRecord",
    "TelegramNotifier",
    "TradePlan",
    "WatchItem",
    "build_deriv_adapter",
    "build_news_note",
    "build_plan",
    "build_trade_plan",
    "chart_url",
    "format_message",
    "format_plan_message",
    "load_analyst_config",
    "load_config",
    "parse_watchlist",
    "run_once",
    "send_telegram",
    "setup_key",
]
