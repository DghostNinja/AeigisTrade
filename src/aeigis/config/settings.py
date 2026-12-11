"""Environment configuration (python-dotenv).

Secrets come ONLY from the environment / .env (gitignored). They are
marked repr=False so they can never leak through logs or tracebacks.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

DEFAULT_OANDA_URL = "https://api-fxpractice.oanda.com"
DEFAULT_DERIV_REST_URL = "https://api.derivws.com"
DEFAULT_DERIV_PUBLIC_WS_URL = (
    "wss://api.derivws.com/trading/v1/options/ws/public"
)
DEFAULT_DB_PATH = "data/aeigis_research.db"


def _get(name: str, default: Optional[str] = None) -> Optional[str]:
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return value.strip()


def _get_list(name: str, default: tuple[str, ...]) -> tuple[str, ...]:
    raw = _get(name)
    if raw is None:
        return default
    values = tuple(
        part.strip().upper() for part in raw.split(",") if part.strip()
    )
    return values or default


@dataclass(frozen=True)
class Settings:
    oanda_api_token: Optional[str] = field(default=None, repr=False)
    oanda_account_id: Optional[str] = None
    oanda_api_url: str = DEFAULT_OANDA_URL
    ccxt_exchange: str = "binance"
    ccxt_api_key: Optional[str] = field(default=None, repr=False)
    ccxt_api_secret: Optional[str] = field(default=None, repr=False)
    deriv_api_token: Optional[str] = field(default=None, repr=False)
    deriv_app_id: Optional[str] = None
    deriv_account_id: Optional[str] = None
    deriv_demo: bool = True
    deriv_rest_url: str = DEFAULT_DERIV_REST_URL
    deriv_public_ws_url: str = DEFAULT_DERIV_PUBLIC_WS_URL
    deriv_execution_drills: bool = False
    db_path: str = DEFAULT_DB_PATH
    http_timeout_seconds: float = 15.0
    freshness_max_age_periods: int = 3
    max_retries: int = 3
    news_filter_enabled: bool = False
    news_window_minutes: int = 30
    news_min_impact: str = "High"
    news_currencies: tuple[str, ...] = ("USD", "EUR", "GBP", "JPY")
    heatmap_top_n: int = 25
    coingecko_vs: str = "usd"

    @property
    def oanda_configured(self) -> bool:
        return bool(self.oanda_api_token and self.oanda_account_id)

    @property
    def deriv_configured(self) -> bool:
        return bool(self.deriv_api_token and self.deriv_app_id)

    def redacted(self) -> dict[str, object]:
        """Safe-to-log view of settings; secrets never appear (spec §8)."""
        return {
            "oanda_api_token": "***" if self.oanda_api_token else None,
            "oanda_account_id": self.oanda_account_id,
            "oanda_api_url": self.oanda_api_url,
            "ccxt_exchange": self.ccxt_exchange,
            "ccxt_api_key": "***" if self.ccxt_api_key else None,
            "ccxt_api_secret": "***" if self.ccxt_api_secret else None,
            "deriv_api_token": "***" if self.deriv_api_token else None,
            "deriv_app_id": self.deriv_app_id,
            "deriv_account_id": self.deriv_account_id,
            "deriv_demo": self.deriv_demo,
            "deriv_rest_url": self.deriv_rest_url,
            "deriv_public_ws_url": self.deriv_public_ws_url,
            "deriv_execution_drills": self.deriv_execution_drills,
            "db_path": self.db_path,
            "http_timeout_seconds": self.http_timeout_seconds,
            "freshness_max_age_periods": self.freshness_max_age_periods,
            "max_retries": self.max_retries,
            "news_filter_enabled": self.news_filter_enabled,
            "news_window_minutes": self.news_window_minutes,
            "news_min_impact": self.news_min_impact,
            "news_currencies": list(self.news_currencies),
            "heatmap_top_n": self.heatmap_top_n,
            "coingecko_vs": self.coingecko_vs,
        }


def load_settings(env_file: str | Path | None = None) -> Settings:
    """Load settings from process env, optionally seeding from a .env file.

    load_dotenv never overrides variables already set in the environment,
    so real env vars win over file values.
    """
    if env_file is not None:
        load_dotenv(env_file, override=False)
    else:
        load_dotenv(override=False)

    return Settings(
        oanda_api_token=_get("OANDA_API_TOKEN"),
        oanda_account_id=_get("OANDA_ACCOUNT_ID"),
        oanda_api_url=_get("OANDA_API_URL", DEFAULT_OANDA_URL) or DEFAULT_OANDA_URL,
        ccxt_exchange=_get("CCXT_EXCHANGE", "binance") or "binance",
        ccxt_api_key=_get("CCXT_API_KEY"),
        ccxt_api_secret=_get("CCXT_API_SECRET"),
        deriv_api_token=_get("DERIV_API_TOKEN"),
        deriv_app_id=_get("DERIV_APP_ID"),
        deriv_account_id=_get("DERIV_ACCOUNT_ID"),
        deriv_demo=(_get("DERIV_DEMO", "true") or "true").lower()
        in {"1", "true", "yes", "on"},
        deriv_rest_url=_get("DERIV_REST_URL", DEFAULT_DERIV_REST_URL)
        or DEFAULT_DERIV_REST_URL,
        deriv_public_ws_url=_get(
            "DERIV_PUBLIC_WS_URL", DEFAULT_DERIV_PUBLIC_WS_URL
        )
        or DEFAULT_DERIV_PUBLIC_WS_URL,
        deriv_execution_drills=(
            _get("DERIV_EXECUTION_DRILLS", "false") or "false"
        ).lower()
        in {"1", "true", "yes", "on"},
        db_path=_get("AEIGIS_DB_PATH", DEFAULT_DB_PATH) or DEFAULT_DB_PATH,
        http_timeout_seconds=float(_get("HTTP_TIMEOUT_SECONDS", "15") or 15),
        freshness_max_age_periods=int(_get("FRESHNESS_MAX_AGE_PERIODS", "3") or 3),
        max_retries=int(_get("MAX_RETRIES", "3") or 3),
        news_filter_enabled=(
            _get("NEWS_FILTER_ENABLED", "false") or "false"
        ).lower()
        in {"1", "true", "yes", "on"},
        news_window_minutes=int(_get("NEWS_WINDOW_MINUTES", "30") or 30),
        news_min_impact=(_get("NEWS_MIN_IMPACT", "High") or "High").title(),
        news_currencies=_get_list(
            "NEWS_CURRENCIES", ("USD", "EUR", "GBP", "JPY")
        ),
        heatmap_top_n=int(_get("HEATMAP_TOP_N", "25") or 25),
        coingecko_vs=(_get("COINGECKO_VS", "usd") or "usd").lower(),
    )
