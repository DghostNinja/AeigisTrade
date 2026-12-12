"""Validated MCP tool input contracts (Phase 6).

These models are deliberately narrower than the internal engine models. In
particular the risk tool has **no** field for risk limits, kill switch state,
approval flags or verdict overrides: those are owned by the server and the
deterministic risk engine (PROJECT_SPEC §5, §14.5).
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

from aeigis.contracts.enums import Side, Timeframe, Venue


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class MarketDataGetInput(_Strict):
    venue: Venue = Venue.OANDA
    symbol: str = Field(min_length=1)
    timeframe: Timeframe
    count: Optional[int] = Field(default=100, ge=1, le=5000)
    start: Optional[datetime] = None
    end: Optional[datetime] = None


class SmcAnalyzeInput(_Strict):
    symbol: str = Field(min_length=1)
    venue: Venue = Venue.OANDA
    as_of: datetime
    h4_candles: list[dict[str, Any]]
    m15_candles: list[dict[str, Any]]
    m5_candles: list[dict[str, Any]]
    spread_ok: Optional[bool] = None


class RiskEvaluateInput(_Strict):
    """Mirror of ``RiskRequest`` *without* any risk-ownership fields.

    ``kill_switch`` is intentionally absent (server-owned) and there is no
    ``approved``/``override``/``force`` field. ``extra="forbid"`` rejects any
    attempt to smuggle one in.
    """

    symbol: str = Field(min_length=1)
    venue: Venue
    side: Side
    entry_price: Decimal
    stop_loss: Optional[Decimal] = None
    take_profit: Optional[Decimal] = None
    spec: dict[str, Any]
    equity: Decimal
    balance: Decimal
    free_margin: Optional[Decimal] = None
    account_leverage: Optional[Decimal] = None
    open_positions: list[dict[str, Any]] = Field(default_factory=list)
    realized_pnl_today: Decimal = Decimal("0")
    realized_pnl_week: Decimal = Decimal("0")
    peak_equity: Optional[Decimal] = None
    recent_outcomes: list[dict[str, Any]] = Field(default_factory=list)
    previous_trade_volume: Optional[Decimal] = None
    previous_trade_risk: Optional[Decimal] = None
    previous_trade_symbol: Optional[str] = None
    existing_exposure: Optional[Decimal] = None
    spread: Optional[Decimal] = None
    commission_per_lot: Optional[Decimal] = None
    slippage_per_side: Decimal = Decimal("0")
    session_time: datetime
    market_data_time: Optional[datetime] = None
    data_complete: bool = True
    news_events: list[dict[str, Any]] = Field(default_factory=list)


class BacktestRunInput(_Strict):
    dataset: dict[str, Any]
    config: Optional[dict[str, Any]] = None
