"""Analyst delivery-layer configuration from the environment.

Secrets (Telegram bot token, Deriv token) come only from environment
variables / ``.env`` and are never logged. All parsing is explicit and fails
loudly on malformed numeric values instead of silently falling back.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Mapping, Optional

from dotenv import load_dotenv

from aeigis.adapters.deriv import (
    DEFAULT_PUBLIC_WS_URL,
    DEFAULT_REST_URL,
    from_deriv_symbol,
)
from aeigis.backtest.config import PRESET_NAMES

#: Gold is deliberately absent. It lost in two independent 180 day windows
#: (PF 0.59 and 0.70, the only instrument negative in both), so it is not part of
#: the traded set. Add ``frxXAUUSD`` back explicitly with ``--symbol`` to test it.
DEFAULT_WATCHLIST = (
    "frxEURGBP,frxGBPUSD,frxUSDCAD,cryBTCUSD"
)
DEFAULT_DASHBOARD_BASE = "http://127.0.0.1:8787"
DEFAULT_STATE_DIR = "data/analyst_state"
DEFAULT_CONTEXT_DB = "data/paper3d.db"


@dataclass(frozen=True)
class WatchItem:
    """One monitored market.

    ``symbol`` is the Deriv short code passed to the adapter, ``display_name``
    is what the user sees and ``chart_symbol`` is the unified symbol used in
    the dashboard link (for example ``EUR/USD``).
    """

    symbol: str
    display_name: str
    chart_symbol: str

    @classmethod
    def from_code(cls, code: str, display_name: Optional[str] = None) -> "WatchItem":
        code = code.strip()
        if not code:
            raise ValueError("watchlist symbol must not be empty")
        unified = from_deriv_symbol(code)
        name = (display_name or unified or code).strip()
        return cls(symbol=code, display_name=name, chart_symbol=unified or code)


def _env(env: Mapping[str, str], name: str, default: Optional[str] = None) -> Optional[str]:
    value = env.get(name)
    if value is None or not value.strip():
        return default
    return value.strip()


def _decimal(env: Mapping[str, str], name: str, default: str) -> Decimal:
    raw = _env(env, name, default) or default
    try:
        return Decimal(str(raw))
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be a decimal number, got {raw!r}") from exc


def _optional_decimal(env: Mapping[str, str], name: str) -> Optional[Decimal]:
    """Env decimal that stays ``None`` when unset, so preset defaults win."""
    raw = _env(env, name)
    if raw is None or not str(raw).strip():
        return None
    try:
        return Decimal(str(raw).strip())
    except (InvalidOperation, ValueError) as exc:
        raise ValueError(f"{name} must be a decimal number, got {raw!r}") from exc


def _integer(env: Mapping[str, str], name: str, default: int) -> int:
    raw = _env(env, name, str(default)) or str(default)
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an integer, got {raw!r}") from exc


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = _env(env, name, str(default)) or str(default)
    try:
        return float(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number, got {raw!r}") from exc


def _boolean(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = (_env(env, name, "true" if default else "false") or "").lower()
    return raw in {"1", "true", "yes", "on"}


def parse_watchlist(raw: Optional[str]) -> tuple[WatchItem, ...]:
    """Parse ``code`` or ``code=Display Name`` entries separated by commas."""
    text = (raw or "").strip() or DEFAULT_WATCHLIST
    items: list[WatchItem] = []
    seen: set[str] = set()
    for part in text.split(","):
        entry = part.strip()
        if not entry:
            continue
        code, separator, display = entry.partition("=")
        code = code.strip()
        if not code:
            raise ValueError(f"invalid watchlist entry {entry!r}")
        # Accept both "code=Display" and "code: Display" without splitting
        # Deriv-style symbols that contain no separator.
        if not separator and ":" in code:
            code, _, display = code.partition(":")
            code = code.strip()
        item = WatchItem.from_code(code, display.strip() if separator else None)
        key = item.symbol.upper()
        if key in seen:
            continue
        seen.add(key)
        items.append(item)
    if not items:
        raise ValueError("AEIGIS_WATCHLIST produced no usable symbols")
    return tuple(items)


@dataclass(frozen=True)
class AnalystConfig:
    telegram_bot_token: Optional[str] = field(default=None, repr=False)
    telegram_chat_id: Optional[str] = None
    watchlist: tuple[WatchItem, ...] = field(
        default_factory=lambda: parse_watchlist(DEFAULT_WATCHLIST)
    )
    risk_pct: Decimal = Decimal("1.5")
    account_balance: Decimal = Decimal("10000")
    alert_interval: int = 300
    dashboard_base: str = DEFAULT_DASHBOARD_BASE
    state_dir: str = DEFAULT_STATE_DIR
    context_db_path: Optional[str] = DEFAULT_CONTEXT_DB
    deriv_api_token: Optional[str] = field(default=None, repr=False)
    deriv_app_id: Optional[str] = None
    deriv_account_id: Optional[str] = None
    deriv_demo: bool = True
    deriv_rest_url: str = DEFAULT_REST_URL
    deriv_public_ws_url: str = DEFAULT_PUBLIC_WS_URL
    http_timeout_seconds: float = 15.0
    max_retries: int = 3
    freshness_max_age_periods: int = 3
    freshness_tolerance: float = 2.0
    ignore_market_gate: bool = False
    smc_preset: str = "tradeable_tcr_hours"
    news_filter_enabled: bool = False
    news_window_minutes: int = 30
    news_min_impact: str = "High"
    telegram_timeout_seconds: float = 10.0
    reward_multiple: Optional[Decimal] = None
    sl_buffer: Decimal = Decimal("0")
    slippage_per_side: Decimal = Decimal("0")

    @property
    def telegram_configured(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_chat_id)

    @property
    def deriv_configured(self) -> bool:
        return bool(self.deriv_api_token and self.deriv_app_id)

    @property
    def dedupe_path(self) -> Path:
        return Path(self.state_dir) / "dedupe.json"

    @property
    def journal_db_path(self) -> Path:
        return Path(self.state_dir) / "analyst_forward.db"

    def symbols(self) -> tuple[str, ...]:
        return tuple(item.symbol for item in self.watchlist)

    def redacted(self) -> dict[str, object]:
        """Safe-to-log view; tokens are replaced by a marker."""
        return {
            "telegram_bot_token": "***" if self.telegram_bot_token else None,
            "telegram_chat_id": self.telegram_chat_id,
            "watchlist": [item.symbol for item in self.watchlist],
            "risk_pct": str(self.risk_pct),
            "account_balance": str(self.account_balance),
            "alert_interval": self.alert_interval,
            "dashboard_base": self.dashboard_base,
            "state_dir": self.state_dir,
            "deriv_api_token": "***" if self.deriv_api_token else None,
            "deriv_app_id": self.deriv_app_id,
            "deriv_demo": self.deriv_demo,
        }

    def with_watchlist(self, items: tuple[WatchItem, ...]) -> "AnalystConfig":
        return replace(self, watchlist=items)

    def with_interval(self, seconds: int) -> "AnalystConfig":
        if seconds <= 0:
            raise ValueError("interval must be > 0")
        return replace(self, alert_interval=int(seconds))

    def with_market_gate_ignored(self, ignored: bool = True) -> "AnalystConfig":
        return replace(self, ignore_market_gate=bool(ignored))

    def with_preset(self, preset: str) -> "AnalystConfig":
        name = str(preset).strip().lower()
        allowed = set(PRESET_NAMES)
        if name not in allowed:
            raise ValueError(
                f"smc preset must be one of {sorted(allowed)}"
            )
        return replace(self, smc_preset=name)


def load_analyst_config(
    env: Optional[Mapping[str, str]] = None,
    *,
    load_env_file: bool = True,
) -> AnalystConfig:
    """Load analyst settings from the environment (and optionally ``.env``)."""
    if load_env_file and env is None:
        load_dotenv(override=False)
    values: Mapping[str, str]
    if env is None:
        import os

        values = os.environ
    else:
        values = env

    watchlist = parse_watchlist(_env(values, "AEIGIS_WATCHLIST", DEFAULT_WATCHLIST))
    context_db = (
        _env(values, "AEIGIS_CONTEXT_DB")
        or _env(values, "AEIGIS_DB_PATH")
        or DEFAULT_CONTEXT_DB
    )
    return AnalystConfig(
        telegram_bot_token=_env(values, "TELEGRAM_BOT_TOKEN"),
        telegram_chat_id=_env(values, "TELEGRAM_CHAT_ID"),
        watchlist=watchlist,
        risk_pct=_decimal(values, "AEIGIS_RISK_PCT", "1.5"),
        account_balance=_decimal(values, "AEIGIS_ACCOUNT_BALANCE", "10000"),
        alert_interval=_integer(values, "AEIGIS_ALERT_INTERVAL", 300),
        dashboard_base=_env(
            values, "AEIGIS_DASHBOARD_BASE", DEFAULT_DASHBOARD_BASE
        )
        or DEFAULT_DASHBOARD_BASE,
        state_dir=_env(values, "AEIGIS_ANALYST_STATE_DIR", DEFAULT_STATE_DIR)
        or DEFAULT_STATE_DIR,
        context_db_path=context_db,
        deriv_api_token=_env(values, "DERIV_API_TOKEN"),
        deriv_app_id=_env(values, "DERIV_APP_ID"),
        deriv_account_id=_env(values, "DERIV_ACCOUNT_ID"),
        deriv_demo=_boolean(values, "DERIV_DEMO", True),
        deriv_rest_url=_env(values, "DERIV_REST_URL", DEFAULT_REST_URL)
        or DEFAULT_REST_URL,
        deriv_public_ws_url=_env(
            values, "DERIV_PUBLIC_WS_URL", DEFAULT_PUBLIC_WS_URL
        )
        or DEFAULT_PUBLIC_WS_URL,
        http_timeout_seconds=_float(values, "HTTP_TIMEOUT_SECONDS", 15.0),
        max_retries=_integer(values, "MAX_RETRIES", 3),
        freshness_max_age_periods=_integer(
            values, "FRESHNESS_MAX_AGE_PERIODS", 3
        ),
        freshness_tolerance=_float(values, "FRESHNESS_TOLERANCE", 2.0),
        ignore_market_gate=_boolean(
            values, "AEIGIS_IGNORE_MARKET_GATE", False
        ),
        smc_preset=(_env(values, "AEIGIS_SMC_PRESET", "tradeable_tcr_hours") or "tradeable_tcr_hours").lower(),
        news_filter_enabled=_boolean(values, "NEWS_FILTER_ENABLED", False),
        news_window_minutes=_integer(values, "NEWS_WINDOW_MINUTES", 30),
        news_min_impact=(_env(values, "NEWS_MIN_IMPACT", "High") or "High").title(),
        telegram_timeout_seconds=_float(values, "TELEGRAM_TIMEOUT_SECONDS", 10.0),
        reward_multiple=_optional_decimal(values, "AEIGIS_REWARD_MULTIPLE"),
        sl_buffer=_decimal(values, "AEIGIS_SL_BUFFER", "0"),
        slippage_per_side=_decimal(values, "AEIGIS_SLIPPAGE_PER_SIDE", "0"),
    )


# Friendly alias for callers that prefer a shorter name.
load_config = load_analyst_config
