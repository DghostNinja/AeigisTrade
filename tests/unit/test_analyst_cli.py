"""Analyst configuration and CLI parsing."""
from __future__ import annotations

from decimal import Decimal

from aeigis.analyst.cli import parse_args
from aeigis.analyst.config import (
    DEFAULT_WATCHLIST,
    load_analyst_config,
    parse_watchlist,
)


def test_cli_parses_once_symbol_dry_run_and_no_send() -> None:
    args = parse_args(
        ["--once", "--symbol", "frxEURUSD", "--dry-run", "--no-send"]
    )
    assert args.once is True
    assert args.symbol == ["frxEURUSD"]
    assert args.dry_run is True
    assert args.no_send is True
    assert args.interval is None


def test_cli_parses_interval_and_comma_symbols() -> None:
    args = parse_args(["--interval", "300", "--symbol", "frxEURUSD,cryBTCUSD"])
    assert args.interval == 300
    assert args.symbol == ["frxEURUSD,cryBTCUSD"]


def test_default_watchlist_has_display_names() -> None:
    items = parse_watchlist(None)
    assert len(items) == 4
    assert tuple(item.symbol for item in items) == tuple(
        DEFAULT_WATCHLIST.split(",")
    )
    mapping = {item.symbol: item.display_name for item in items}
    assert mapping["frxEURGBP"] == "EUR/GBP"
    assert mapping["frxGBPUSD"] == "GBP/USD"
    assert mapping["frxUSDCAD"] == "USD/CAD"
    assert mapping["cryBTCUSD"] == "BTC/USD"
    # Gold is excluded from the traded set; it lost two independent 180 day runs.
    assert "frxXAUUSD" not in mapping


def test_watchlist_accepts_explicit_display_names() -> None:
    items = parse_watchlist("frxEURUSD=Euro, cryBTCUSD = Bitcoin")
    assert items[0].display_name == "Euro"
    assert items[1].display_name == "Bitcoin"
    assert items[1].chart_symbol == "BTC/USD"


def test_config_env_overrides_and_defaults() -> None:
    config = load_analyst_config(
        {
            "AEIGIS_WATCHLIST": "frxEURUSD=Euro",
            "AEIGIS_RISK_PCT": "0.5",
            "AEIGIS_ACCOUNT_BALANCE": "25000",
            "AEIGIS_ALERT_INTERVAL": "120",
            "AEIGIS_DASHBOARD_BASE": "http://localhost:9000",
            "TELEGRAM_BOT_TOKEN": "token",
            "TELEGRAM_CHAT_ID": "42",
        },
        load_env_file=False,
    )
    assert config.watchlist[0].display_name == "Euro"
    assert config.risk_pct == Decimal("0.5")
    assert config.account_balance == Decimal("25000")
    assert config.alert_interval == 120
    assert config.dashboard_base == "http://localhost:9000"
    assert config.telegram_configured is True
    assert "token" not in repr(config)
    assert config.redacted()["telegram_bot_token"] == "***"


def test_config_has_safe_defaults() -> None:
    config = load_analyst_config({}, load_env_file=False)
    assert config.risk_pct == Decimal("1.5")
    assert config.account_balance == Decimal("10000")
    assert config.alert_interval == 300
    assert config.dashboard_base == "http://127.0.0.1:8787"
    assert config.telegram_configured is False
    assert len(config.watchlist) == 4
    assert "frxXAUUSD" not in config.symbols()
