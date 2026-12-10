"""Live-data / polling wrapper for Phase 7 paper trading.

This module is deliberately kept OUT of the deterministic decision path. It is
the only part of ``aeigis.forward`` that fetches market data or reads a clock.
It feeds *closed* candles into ``PaperEngine``; all analysis, risk and simulated
execution decisions remain in the deterministic core.

PAPER only: no order-submission method exists here or anywhere in the forward
package. CCXT public OHLCV needs no API keys; the OANDA path raises
``AdapterNotConfigured`` (and callers skip cleanly) when credentials are absent.
"""
from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Optional

from aeigis.adapters.ccxt import CcxtAdapter
from aeigis.adapters.deriv import DerivAdapter
from aeigis.adapters.errors import DataUnavailableError, VenueRequestError
from aeigis.adapters.oanda import OandaAdapter
from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.config.settings import Settings, load_settings
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.forward.engine import ForwardSymbol, PaperEngine
from aeigis.forward.models import ForwardResult, PerformanceSnapshot
from aeigis.forward.store import ForwardLog

H4_COUNT = 240
M15_COUNT = 400
M5_COUNT = 600


class AdapterNotConfigured(Exception):
    """Raised when a venue adapter cannot be built without credentials."""


@dataclass(frozen=True)
class LiveDataConfig:
    symbol: str = "BTC/USDT"
    venue: Venue = Venue.CCXT
    h4_count: int = H4_COUNT
    m15_count: int = M15_COUNT
    m5_count: int = M5_COUNT


@dataclass(frozen=True)
class LiveCycleResult:
    dataset: MarketDataset
    result: ForwardResult
    snapshot: PerformanceSnapshot


def build_adapter(
    venue: Venue,
    settings: Optional[Settings] = None,
):
    """Build a read-only market-data adapter or raise a clean skip error."""
    cfg = settings or load_settings()
    if venue is Venue.CCXT:
        return CcxtAdapter(
            cfg.ccxt_exchange,
            api_key=cfg.ccxt_api_key,
            api_secret=cfg.ccxt_api_secret,
            timeout_ms=int(cfg.http_timeout_seconds * 1000),
            max_retries=cfg.max_retries,
        )
    if venue is Venue.OANDA:
        if not cfg.oanda_configured:
            raise AdapterNotConfigured(
                "OANDA_TOKEN/OANDA_ACCOUNT_ID not set; skipping OANDA paper data"
            )
        return OandaAdapter(
            cfg.oanda_api_token or "",
            cfg.oanda_account_id or "",
            api_url=cfg.oanda_api_url,
            timeout=cfg.http_timeout_seconds,
            max_retries=cfg.max_retries,
        )
    if venue is Venue.DERIV:
        if not cfg.deriv_configured:
            raise AdapterNotConfigured(
                "DERIV_API_TOKEN/DERIV_APP_ID not set; skipping Deriv paper data"
            )
        return DerivAdapter(
            cfg.deriv_api_token or "",
            cfg.deriv_app_id or "",
            account_id=cfg.deriv_account_id,
            demo=cfg.deriv_demo,
            rest_url=cfg.deriv_rest_url,
            public_ws_url=cfg.deriv_public_ws_url,
            timeout=cfg.http_timeout_seconds,
            max_retries=cfg.max_retries,
        )
    raise AdapterNotConfigured(f"unsupported live venue for paper mode: {venue}")


def fetch_symbol_data(
    adapter,
    data_config: LiveDataConfig,
) -> SymbolData:
    """Fetch recent closed H4/M15/M5 candles plus a verified symbol spec."""
    symbol = data_config.symbol
    spec = adapter.get_symbol_spec(symbol)
    h4 = adapter.get_candles(
        symbol, Timeframe.H4, count=data_config.h4_count, include_forming=False
    )
    m15 = adapter.get_candles(
        symbol, Timeframe.M15, count=data_config.m15_count, include_forming=False
    )
    m5 = adapter.get_candles(
        symbol, Timeframe.M5, count=data_config.m5_count, include_forming=False
    )
    spread = None
    try:
        spread = adapter.get_ticker(symbol).spread
    except (DataUnavailableError, VenueRequestError, ConnectionError, OSError):
        spread = None
    if spread is None:
        spread = spec.spread_typical
    return SymbolData(
        symbol=symbol,
        venue=adapter.venue,
        spec=spec,
        h4=tuple(h4),
        m15=tuple(m15),
        m5=tuple(m5),
        spread=spread,
        commission_per_lot=spec.commission_per_lot,
    )


def _dataset(item: SymbolData, venue: Venue) -> MarketDataset:
    return MarketDataset(
        (item,),
        dataset_ref=f"live:{venue.value}:{item.symbol}",
    )


def run_live_paper_cycle(
    adapter,
    data_config: Optional[LiveDataConfig] = None,
    config: Optional[BacktestConfig] = None,
    *,
    session_id: Optional[str] = None,
    log: Optional[ForwardLog] = None,
) -> LiveCycleResult:
    """Fetch recent closed candles and run one complete paper replay over them.

    Used by the live smoke test and by the polling wrapper's bootstrap.
    """
    cfg = config or BacktestConfig()
    data_cfg = data_config or LiveDataConfig()
    item = fetch_symbol_data(adapter, data_cfg)
    dataset = _dataset(item, adapter.venue)
    resolved_id = session_id or (
        f"paper-live:{adapter.venue.value}:{item.symbol}:"
        f"{cfg.config_hash[:12]}:{dataset.data_start.isoformat()}"
    )
    engine = PaperEngine(
        cfg, ForwardSymbol.from_dataset(dataset), session_id=resolved_id, log=log
    )
    if log is not None:
        log.start_session(
            session_id=resolved_id,
            mode="PAPER",
            config=cfg,
            symbols=(item.symbol,),
            data_start=dataset.data_start,
            data_end=dataset.data_end,
            created_at=dataset.data_start,
        )
    engine.ingest((*item.h4, *item.m15, *item.m5))
    engine.advance(finalize=True, end=dataset.data_end)
    if log is not None:
        log.finish_session(resolved_id, data_end=dataset.data_end)
    result = engine.result()
    return LiveCycleResult(dataset=dataset, result=result, snapshot=result.snapshot)


class LivePaperRunner:
    """Polling wrapper: fetch closed candles, ingest, advance, snapshot.

    Wall-clock sleep lives here only. It never places orders; it feeds the
    deterministic ``PaperEngine``. Not exercised against the network in tests.
    """

    def __init__(
        self,
        adapter,
        data_config: Optional[LiveDataConfig] = None,
        config: Optional[BacktestConfig] = None,
        *,
        session_id: Optional[str] = None,
        log: Optional[ForwardLog] = None,
        poll_interval_seconds: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.adapter = adapter
        self.data_config = data_config or LiveDataConfig()
        self.config = config or BacktestConfig()
        self.log = log
        self.poll_interval_seconds = poll_interval_seconds
        self._sleep = sleep
        self.engine: Optional[PaperEngine] = None
        self.session_id = session_id

    def bootstrap(self) -> PerformanceSnapshot:
        item = fetch_symbol_data(self.adapter, self.data_config)
        dataset = _dataset(item, self.adapter.venue)
        if self.session_id is None:
            self.session_id = (
                f"paper-live:{self.adapter.venue.value}:{item.symbol}:"
                f"{self.config.config_hash[:12]}:{dataset.data_start.isoformat()}"
            )
        self.engine = PaperEngine(
            self.config,
            ForwardSymbol.from_dataset(dataset),
            session_id=self.session_id,
            log=self.log,
        )
        if self.log is not None:
            self.log.start_session(
                session_id=self.session_id,
                mode="PAPER",
                config=self.config,
                symbols=(item.symbol,),
                data_start=dataset.data_start,
                data_end=dataset.data_end,
                created_at=dataset.data_start,
            )
        self.engine.ingest((*item.h4, *item.m15, *item.m5))
        self.engine.advance(finalize=False)
        return self.engine.snapshot()

    def poll_once(self) -> PerformanceSnapshot:
        if self.engine is None:
            return self.bootstrap()
        item = fetch_symbol_data(self.adapter, self.data_config)
        self.engine.ingest((*item.h4, *item.m15, *item.m5))
        self.engine.advance(finalize=False)
        return self.engine.snapshot()

    def run(self, max_iterations: Optional[int] = None) -> PerformanceSnapshot:
        snapshot = self.bootstrap()
        iteration = 0
        while max_iterations is None or iteration < max_iterations:
            self._sleep(self.poll_interval_seconds)
            snapshot = self.poll_once()
            iteration += 1
        return snapshot

    def result(self) -> ForwardResult:
        if self.engine is None:
            raise RuntimeError("runner has not been bootstrapped")
        return self.engine.result()
