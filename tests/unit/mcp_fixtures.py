"""Shared helpers for the Phase 6 MCP contract tests."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Mapping, Optional, Sequence

from aeigis.contracts.enums import Timeframe
from aeigis.contracts.market import Candle
from aeigis.mcp.tools import AeigisTools
from aeigis.risk.config import RiskConfig
from aeigis.smc.config import SMCConfig
from tests.unit.risk_fixtures import make_request
from tests.unit.smc_fixtures import (
    AS_OF,
    H4_BULLISH,
    H4_START,
    M15_BOS,
    M15_START,
    M5_CONFIRM,
    M5_START,
    SYMBOL,
    make_series,
)

UTC = timezone.utc
FIXTURE_NOW = datetime(2026, 6, 1, 11, 36, tzinfo=UTC)


class FakeAdapter:
    venue = "OANDA"

    def __init__(
        self,
        candles: Sequence[Candle] = (),
        *,
        error: Optional[Exception] = None,
    ) -> None:
        self.candles = list(candles)
        self.error = error
        self.calls: list[dict[str, Any]] = []

    def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        count: Optional[int] = None,
        start: Optional[datetime] = None,
        end: Optional[datetime] = None,
        include_forming: bool = True,
    ) -> list[Candle]:
        self.calls.append(
            {
                "symbol": symbol,
                "timeframe": timeframe,
                "count": count,
                "start": start,
                "end": end,
                "include_forming": include_forming,
            }
        )
        if self.error is not None:
            raise self.error
        return list(self.candles)


def make_tools(
    adapter: Optional[FakeAdapter] = None,
    *,
    smc_config: Optional[SMCConfig] = None,
    risk_config: Optional[RiskConfig] = None,
    kill_switch: bool = False,
    now: datetime = FIXTURE_NOW,
) -> AeigisTools:
    return AeigisTools(
        adapter_factory=lambda venue: adapter,
        smc_config=smc_config or SMCConfig(swing_lookback=1, require_liquidity_sweep=False, require_inducement=False, require_fvg_in_ob=False, require_premium_discount_entry=False, require_trade_window=False, min_target_clearance=0.0, continuation_preference=False),
        risk_config=risk_config or RiskConfig(risk_per_trade_pct=Decimal("0.5")),
        kill_switch=kill_switch,
        now=lambda: now,
    )


def candle_payloads(candles: Sequence[Candle]) -> list[dict[str, Any]]:
    return [candle.model_dump(mode="json") for candle in candles]


def smc_payload(**overrides: Any) -> dict[str, Any]:
    payload = {
        "symbol": SYMBOL,
        "venue": "OANDA",
        "as_of": AS_OF.isoformat(),
        "h4_candles": candle_payloads(
            make_series(Timeframe.H4, H4_BULLISH, H4_START)
        ),
        "m15_candles": candle_payloads(
            make_series(Timeframe.M15, M15_BOS, M15_START)
        ),
        "m5_candles": candle_payloads(
            make_series(Timeframe.M5, M5_CONFIRM, M5_START)
        ),
    }
    payload.update(overrides)
    return payload


def risk_payload(**overrides: Any) -> dict[str, Any]:
    payload = make_request().model_dump(mode="json")
    payload.pop("kill_switch", None)  # server-owned; never accepted via MCP
    payload.update(overrides)
    return payload


def dataset_payload(dataset: Any) -> dict[str, Any]:
    symbols = []
    for item in dataset.symbols:
        symbols.append(
            {
                "symbol": item.symbol,
                "venue": item.venue.value,
                "spec": item.spec.model_dump(mode="json"),
                "spread": item.spread,
                "commission_per_lot": item.commission_per_lot,
                "h4": candle_payloads(item.h4),
                "m15": candle_payloads(item.m15),
                "m5": candle_payloads(item.m5),
            }
        )
    return {"dataset_ref": dataset.dataset_ref, "symbols": symbols}


def forming_m5() -> Candle:
    return make_series(
        Timeframe.M5,
        [("1.1000", "1.1010", "1.0990", "1.1005")],
        datetime(2026, 6, 1, 11, 35, tzinfo=UTC),
    )[0]


def closed_m5() -> list[Candle]:
    return make_series(Timeframe.M5, M5_CONFIRM, M5_START)


def as_mapping(value: Mapping[str, Any]) -> dict[str, Any]:
    return dict(value)
