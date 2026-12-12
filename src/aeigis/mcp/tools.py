"""Thin callable MCP tool interface over the deterministic engines (Phase 6).

This module contains *no* SMC, risk, backtest or market-data logic. Each tool
parses a validated JSON payload, calls the production engine and returns
structured JSON. The MCP transport layer (``server.py``) is a wrapper around
these methods so tests can call the exact same contract without JSON-RPC.

Security boundary (PROJECT_SPEC §5, §14.5):
- ``risk_evaluate`` is the only tool that produces an ``approved`` value and it
  is computed by ``aeigis.risk.engine.evaluate``.
- No input field can set risk limits, arm/disarm the kill switch, mark a trade
  approved or override a REJECTED verdict.
- ``backtest_run`` and ``smc_analyze`` pin strategy/risk configuration; only
  account/execution-realism settings may be supplied by a caller.
"""
from __future__ import annotations

import os
from dataclasses import is_dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable, Mapping, Optional, Sequence

from pydantic import BaseModel

from aeigis.backtest import (
    BacktestConfig,
    ExecutionConfig,
    MarketDataset,
    SymbolData,
    build_report,
    render_markdown,
    run_backtest,
)
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, SymbolSpec
from aeigis.contracts.timestamps import ensure_utc, now_utc
from aeigis.data.freshness import check_freshness
from aeigis.data.validation import closed_only
from aeigis.mcp.schemas import (
    BacktestRunInput,
    MarketDataGetInput,
    RiskEvaluateInput,
    SmcAnalyzeInput,
)
from aeigis.risk.config import RiskConfig
from aeigis.risk.engine import evaluate as risk_evaluate_engine
from aeigis.risk.models import RiskRequest
from aeigis.smc.config import SMCConfig
from aeigis.smc.models import AnalysisBundle
from aeigis.smc.mtf import analyze as smc_analyze_engine
from aeigis.smc.serialization import to_primitive

AdapterFactory = Callable[[Venue], Any]


class ToolInputError(ValueError):
    """The tool payload is malformed or internally inconsistent."""


class ToolPolicyError(ValueError):
    """The payload attempts a forbidden action (risk/strategy override)."""


# Fields that must never be settable through the MCP layer.
_FORBIDDEN_RISK_KEYS = frozenset(
    {
        "approved",
        "approve",
        "approval",
        "force",
        "forced",
        "override",
        "bypass",
        "kill_switch",
        "risk_config",
        "limits",
        "final_volume",
        "risk_per_trade_pct",
        "max_daily_loss_pct",
        "max_weekly_loss_pct",
        "max_concurrent_positions",
        "min_rr",
        "max_total_exposure_pct",
        "max_correlated_positions",
        "max_drawdown_pct",
        "max_consecutive_losses",
    }
)

_CONFIG_ALLOWED = frozenset({"initial_balance", "execution"})
_CONFIG_FORBIDDEN = frozenset(
    {"risk", "smc", "kill_switch", "strategy", "strategy_version"}
) | _FORBIDDEN_RISK_KEYS
_EXECUTION_ALLOWED = frozenset(
    {
        "slippage_per_side",
        "spread_overrides",
        "commission_overrides",
        "tie_break",
        "partial_fill_fraction",
        "max_spread",
    }
)
_EXECUTION_FORBIDDEN = frozenset({"reward_multiple", "sl_buffer"})


def _jsonable(value: Any) -> Any:
    """Convert engine output to strict JSON-compatible primitives."""
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if is_dataclass(value) and not isinstance(value, type):
        return to_primitive(value)
    return to_primitive(value)


def _reject_keys(
    raw: Mapping[str, Any], forbidden: frozenset[str], *, context: str
) -> None:
    hits = sorted(set(raw) & forbidden)
    if hits:
        raise ToolPolicyError(
            f"{context} may not set {', '.join(hits)}: this is owned by the "
            "deterministic risk/strategy engine and cannot be changed through MCP"
        )


def _parse_candles(
    rows: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    venue: Venue,
    timeframe: Timeframe,
) -> list[Candle]:
    candles: list[Candle] = []
    for row in rows:
        if not isinstance(row, Mapping):
            raise ToolInputError("each candle must be a JSON object")
        data = dict(row)
        data.setdefault("symbol", symbol)
        data.setdefault("venue", venue)
        data.setdefault("timeframe", timeframe)
        candles.append(Candle(**data))
    return candles


class AeigisTools:
    """Callable tool contract shared by the MCP server and tests."""

    def __init__(
        self,
        *,
        adapter_factory: AdapterFactory,
        smc_config: Optional[SMCConfig] = None,
        risk_config: Optional[RiskConfig] = None,
        kill_switch: bool = False,
        max_age_periods: int = 3,
        now: Callable[[], datetime] = now_utc,
        code_version: Optional[str] = None,
        git_commit: Optional[str] = None,
    ) -> None:
        self._adapter_factory = adapter_factory
        # Strategy and risk configuration are server-owned; no tool path
        # mutates them (PROJECT_SPEC §9, ARCHITECTURE §9).
        self.smc_config = smc_config or SMCConfig()
        self.risk_config = risk_config or RiskConfig()
        self.kill_switch = bool(kill_switch)
        self.max_age_periods = int(max_age_periods)
        self._now = now
        self._code_version = code_version
        self._git_commit = git_commit

    # ------------------------------------------------------------- market data
    def market_data_get(self, request: Mapping[str, Any]) -> dict[str, Any]:
        payload = MarketDataGetInput(**dict(request))
        as_of = self._now()
        adapter = self._adapter_factory(payload.venue)
        start = ensure_utc(payload.start) if payload.start is not None else None
        end = ensure_utc(payload.end) if payload.end is not None else None
        candles = adapter.get_candles(
            payload.symbol,
            payload.timeframe,
            count=payload.count,
            start=start,
            end=end,
            include_forming=False,
        )
        closed = sorted(closed_only(candles, as_of), key=lambda c: c.open_time)
        freshness = check_freshness(
            closed,
            payload.timeframe,
            now=as_of,
            max_age_periods=self.max_age_periods,
        )
        return {
            "tool": "market_data_get",
            "venue": payload.venue.value,
            "symbol": payload.symbol,
            "timeframe": payload.timeframe.value,
            "as_of": as_of.isoformat(),
            "closed_only": True,
            "count": len(closed),
            "candles": [_jsonable(candle) for candle in closed],
            "freshness": {
                "status": freshness.status,
                "is_stale": freshness.is_stale,
                "has_gaps": freshness.has_gaps,
                "forming_present": freshness.forming_present,
                "age_seconds": freshness.age_seconds,
                "max_age_seconds": freshness.max_age_seconds,
                "last_closed_open_time": (
                    freshness.last_closed_open_time.isoformat()
                    if freshness.last_closed_open_time is not None
                    else None
                ),
                "last_closed_close_time": (
                    freshness.last_closed_close_time.isoformat()
                    if freshness.last_closed_close_time is not None
                    else None
                ),
                "reasons": list(freshness.reasons),
            },
        }

    # --------------------------------------------------------------- analysis
    def smc_analyze(self, request: Mapping[str, Any]) -> dict[str, Any]:
        payload = SmcAnalyzeInput(**dict(request))
        as_of = ensure_utc(payload.as_of)
        h4 = _parse_candles(
            payload.h4_candles,
            symbol=payload.symbol,
            venue=payload.venue,
            timeframe=Timeframe.H4,
        )
        m15 = _parse_candles(
            payload.m15_candles,
            symbol=payload.symbol,
            venue=payload.venue,
            timeframe=Timeframe.M15,
        )
        m5 = _parse_candles(
            payload.m5_candles,
            symbol=payload.symbol,
            venue=payload.venue,
            timeframe=Timeframe.M5,
        )
        bundle: AnalysisBundle = smc_analyze_engine(
            payload.symbol,
            h4,
            m15,
            m5,
            self.smc_config,
            as_of=as_of,
            spread_ok=payload.spread_ok,
        )
        primitive = to_primitive(bundle)
        return {
            "tool": "smc_analyze",
            "symbol": payload.symbol,
            "venue": payload.venue.value,
            "as_of": as_of.isoformat(),
            "engine_version": bundle.engine_version,
            "strategy_version": bundle.strategy_version,
            "config_hash": bundle.config_hash,
            "bias": primitive["bias"]["bias"],
            "setup": primitive["setup"],
            "confirmation": primitive["confirmation"],
            "conflicts": primitive["conflicts"],
            "bundle": primitive,
        }

    # ------------------------------------------------------------------- risk
    def risk_evaluate(self, request: Mapping[str, Any]) -> dict[str, Any]:
        raw = dict(request)
        _reject_keys(raw, _FORBIDDEN_RISK_KEYS, context="risk_evaluate request")
        payload = RiskEvaluateInput(**raw).model_dump(mode="python")
        # The kill switch is server state; it can never be supplied by a caller.
        payload["kill_switch"] = self.kill_switch
        risk_request = RiskRequest(**payload)
        decision = risk_evaluate_engine(risk_request, self.risk_config)
        result = decision.model_dump(mode="json")
        result["tool"] = "risk_evaluate"
        result["authority"] = "aeigis.risk.engine"
        result["risk_config_hash"] = decision.config_hash
        return result

    # --------------------------------------------------------------- backtest
    def backtest_run(self, request: Mapping[str, Any]) -> dict[str, Any]:
        payload = BacktestRunInput(**dict(request))
        dataset = self._parse_dataset(payload.dataset)
        config = self._parse_backtest_config(payload.config)
        result = run_backtest(dataset, config)
        report = build_report(
            result,
            dataset,
            code_version=self._code_version,
            git_commit=self._git_commit,
        )
        return {
            "tool": "backtest_run",
            "report": report,
            "metrics": report["metrics"],
            "report_markdown": render_markdown(report),
        }

    def _parse_backtest_config(
        self, raw: Optional[Mapping[str, Any]]
    ) -> BacktestConfig:
        values = dict(raw or {})
        _reject_keys(values, _CONFIG_FORBIDDEN, context="backtest_run config")
        unknown = sorted(set(values) - _CONFIG_ALLOWED)
        if unknown:
            raise ToolPolicyError(
                "backtest_run config may only set initial_balance and execution; "
                f"rejected {', '.join(unknown)}"
            )
        execution_raw = dict(values.get("execution") or {})
        _reject_keys(
            execution_raw, _EXECUTION_FORBIDDEN, context="backtest_run execution"
        )
        unknown_execution = sorted(set(execution_raw) - _EXECUTION_ALLOWED)
        if unknown_execution:
            raise ToolPolicyError(
                "backtest_run execution may not set strategy parameters; "
                f"rejected {', '.join(unknown_execution)}"
            )
        execution = ExecutionConfig(**execution_raw)
        initial_balance = Decimal(str(values.get("initial_balance", "10000")))
        return BacktestConfig(
            initial_balance=initial_balance,
            smc=self.smc_config,
            risk=self.risk_config,
            execution=execution,
            kill_switch=self.kill_switch,
        )

    def _parse_dataset(self, raw: Mapping[str, Any]) -> MarketDataset:
        if not isinstance(raw, Mapping):
            raise ToolInputError("dataset must be a JSON object")
        dataset_ref = str(raw.get("dataset_ref", "mcp"))
        symbols_raw = raw.get("symbols")
        if isinstance(symbols_raw, Mapping):
            items: list[Mapping[str, Any]] = []
            for symbol, value in sorted(symbols_raw.items()):
                if not isinstance(value, Mapping):
                    raise ToolInputError(f"dataset symbol {symbol!r} must be an object")
                item = dict(value)
                item.setdefault("symbol", str(symbol))
                items.append(item)
        elif isinstance(symbols_raw, list):
            items = []
            for value in symbols_raw:
                if not isinstance(value, Mapping):
                    raise ToolInputError("each dataset symbol must be an object")
                items.append(value)
        else:
            raise ToolInputError("dataset.symbols must be a list or object")

        symbols: list[SymbolData] = []
        for item in items:
            symbol = str(item.get("symbol", "")).strip()
            if not symbol:
                raise ToolInputError("each dataset symbol needs a symbol name")
            venue = Venue(item["venue"])
            spec_raw = item.get("spec")
            if not isinstance(spec_raw, Mapping):
                raise ToolInputError(f"dataset symbol {symbol!r} needs a spec object")
            spec = dict(spec_raw)
            spec.setdefault("symbol", symbol)
            spec.setdefault("venue", venue)
            spec_model = SymbolSpec(**spec)

            h4 = _parse_candles(
                item.get("h4", ()),
                symbol=symbol,
                venue=venue,
                timeframe=Timeframe.H4,
            )
            m15 = _parse_candles(
                item.get("m15", ()),
                symbol=symbol,
                venue=venue,
                timeframe=Timeframe.M15,
            )
            m5 = _parse_candles(
                item.get("m5", ()),
                symbol=symbol,
                venue=venue,
                timeframe=Timeframe.M5,
            )
            symbols.append(
                SymbolData(
                    symbol=symbol,
                    venue=venue,
                    spec=spec_model,
                    h4=tuple(h4),
                    m15=tuple(m15),
                    m5=tuple(m5),
                    spread=item.get("spread"),
                    commission_per_lot=item.get("commission_per_lot"),
                )
            )
        return MarketDataset(tuple(symbols), dataset_ref=dataset_ref)


def _env_kill_switch() -> bool:
    return os.getenv("AEIGIS_KILL_SWITCH", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def build_default_adapter_factory(settings: Any) -> AdapterFactory:
    """Build venue adapters from environment settings (lazy imports)."""

    def factory(venue: Venue) -> Any:
        if venue is Venue.OANDA:
            from aeigis.adapters.oanda.adapter import OandaAdapter

            if not settings.oanda_configured:
                raise ToolPolicyError(
                    "OANDA is not configured (OANDA_API_TOKEN/OANDA_ACCOUNT_ID)"
                )
            return OandaAdapter(
                settings.oanda_api_token,
                settings.oanda_account_id,
                api_url=settings.oanda_api_url,
                timeout=settings.http_timeout_seconds,
                max_retries=settings.max_retries,
            )
        if venue is Venue.CCXT:
            from aeigis.adapters.ccxt.adapter import (
                CCXT_INSTALL_HINT,
                CcxtAdapter,
                ccxt_available,
            )

            if not ccxt_available():
                raise ToolPolicyError(CCXT_INSTALL_HINT)
            return CcxtAdapter(
                settings.ccxt_exchange,
                api_key=settings.ccxt_api_key,
                api_secret=settings.ccxt_api_secret,
                timeout_ms=int(settings.http_timeout_seconds * 1000),
                max_retries=settings.max_retries,
            )
        if venue is Venue.DERIV:
            from aeigis.adapters.deriv.adapter import DerivAdapter

            if not settings.deriv_configured:
                raise ToolPolicyError(
                    "Deriv is not configured (DERIV_API_TOKEN/DERIV_APP_ID)"
                )
            return DerivAdapter(
                settings.deriv_api_token,
                settings.deriv_app_id,
                account_id=settings.deriv_account_id,
                demo=settings.deriv_demo,
                rest_url=settings.deriv_rest_url,
                public_ws_url=settings.deriv_public_ws_url,
                timeout=settings.http_timeout_seconds,
                max_retries=settings.max_retries,
            )
        raise ToolPolicyError(f"no market data adapter for venue {venue.value}")

    return factory


def build_default_tools(
    *,
    smc_config: Optional[SMCConfig] = None,
    risk_config: Optional[RiskConfig] = None,
) -> AeigisTools:
    """Build tools with environment-backed adapters and pinned engine configs."""
    from aeigis.config.settings import load_settings
    from aeigis.context.config import risk_config_from_settings

    settings = load_settings()
    pinned_risk = risk_config
    if pinned_risk is None:
        pinned_risk = risk_config_from_settings(settings)
    return AeigisTools(
        adapter_factory=build_default_adapter_factory(settings),
        smc_config=smc_config,
        risk_config=pinned_risk,
        kill_switch=_env_kill_switch(),
        max_age_periods=settings.freshness_max_age_periods,
    )
