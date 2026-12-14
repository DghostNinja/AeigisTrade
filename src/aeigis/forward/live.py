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
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Callable, Optional, Sequence

from aeigis.adapters.deriv import DerivAdapter
from aeigis.adapters.errors import DataUnavailableError, VenueRequestError
from aeigis.adapters.oanda import OandaAdapter
from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.config.settings import Settings, load_settings
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.forward.engine import (
    ForwardSymbol,
    PaperEngine,
    run_paper_session,
)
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
    page_size: int = 1400
    # Simulation-only minimum volume. Deriv exposes a minimum *stake* of one
    # account-currency unit, but the paper fill model sizes in price units
    # (``tick_value / tick_size == 1``). Setting this to the venue volume step
    # keeps simulated unit-based fills executable without changing the venue
    # adapter's real-order constraints.
    paper_min_volume: Optional[Decimal] = None


@dataclass(frozen=True)
class LiveCycleResult:
    dataset: MarketDataset
    result: ForwardResult
    snapshot: PerformanceSnapshot


@dataclass(frozen=True)
class LiveSessionResult:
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
        from aeigis.adapters.ccxt.adapter import (
            CCXT_INSTALL_HINT,
            CcxtAdapter,
            ccxt_available,
        )

        if not ccxt_available():
            raise AdapterNotConfigured(CCXT_INSTALL_HINT)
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


def _clean_series(
    candles: Sequence, timeframe: Timeframe
) -> tuple:
    """Drop forming/unaligned/duplicate bars, keep the newest per open_time."""
    bucket: dict[datetime, object] = {}
    for candle in candles:
        if not candle.is_closed or candle.timeframe is not timeframe:
            continue
        if int(candle.open_time.timestamp()) % timeframe.seconds != 0:
            # Page boundaries can return a partial first candle. Dropping it is
            # the only correct choice: never shift or fabricate a bar.
            continue
        bucket[candle.open_time] = candle
    return tuple(bucket[key] for key in sorted(bucket))


def _require_coverage(
    ordered: Sequence,
    *,
    symbol: str,
    timeframe: Timeframe,
    count: int,
    min_coverage: float,
) -> None:
    """Fail loudly when a fetch silently returned a truncated series.

    Paging walks backwards and stops on the first empty page or
    ``DataUnavailableError``, so a transient venue hiccup used to hand back a
    short series. A backtest then quietly ran on partial data: one instrument
    produced zero trades and every other count changed, and nothing in the report
    said so. Research runs pass ``min_coverage`` close to 1 so that can no longer
    happen unnoticed.
    """
    if min_coverage <= 0:
        return
    required = int(count * float(min_coverage))
    if len(ordered) < required:
        raise DataUnavailableError(
            f"{symbol} {timeframe.value}: only {len(ordered)} of {count} closed "
            f"candles available (minimum {required}); refusing to run on a "
            "truncated series"
        )


def _fetch_history(
    adapter,
    symbol: str,
    timeframe: Timeframe,
    count: int,
    *,
    page_size: int,
    max_pages: int = 60,
    min_coverage: float = 0.0,
) -> tuple:
    """Fetch ``count`` closed candles, paging backwards when needed.

    Deriv caps a single response at roughly 2,000 points, so a request for a
    deeper window must walk backwards with ``end``. Each page is de-duplicated
    and cleaned; the newest ``count`` aligned bars are returned. Nothing is
    interpolated or fabricated. With ``min_coverage`` above zero a short series
    raises instead of being returned.
    """
    count = max(1, int(count))
    page_size = max(1, min(int(page_size), count))
    if count <= page_size:
        raw = adapter.get_candles(
            symbol, timeframe, count=count, include_forming=False
        )
        cleaned = _clean_series(raw, timeframe)[-count:]
        _require_coverage(
            cleaned,
            symbol=symbol,
            timeframe=timeframe,
            count=count,
            min_coverage=min_coverage,
        )
        return cleaned

    collected: dict[datetime, object] = {}
    end: Optional[datetime] = None
    page_attempts = 4
    failures = 0
    for _ in range(max_pages):
        try:
            page = adapter.get_candles(
                symbol,
                timeframe,
                count=page_size,
                end=end,
                include_forming=False,
            )
            failures = 0
        except DataUnavailableError:
            # One transient venue error must not silently truncate the series:
            # retry the same page, and only give up after several failures in a
            # row. The coverage guard below then decides whether the short result
            # is acceptable.
            failures += 1
            if failures >= page_attempts:
                break
            time.sleep(0.4 * failures)
            continue
        if not page:
            break
        cleaned = _clean_series(page, timeframe)
        added = 0
        for candle in cleaned:
            if candle.open_time not in collected:
                collected[candle.open_time] = candle
                added += 1
        if added == 0:
            break
        oldest = min(candle.open_time for candle in page)
        end = oldest - timedelta(seconds=1)
        if len(collected) >= count:
            break
    ordered = [collected[key] for key in sorted(collected)]
    _require_coverage(
        ordered,
        symbol=symbol,
        timeframe=timeframe,
        count=count,
        min_coverage=min_coverage,
    )
    return tuple(ordered[-count:])


def fetch_symbol_data(
    adapter,
    data_config: LiveDataConfig,
    *,
    min_coverage: float = 0.0,
) -> SymbolData:
    """Fetch recent closed H4/M15/M5 candles plus a verified symbol spec."""
    symbol = data_config.symbol
    spec = adapter.get_symbol_spec(symbol)
    if data_config.paper_min_volume is not None:
        spec = spec.model_copy(
            update={"min_volume": Decimal(str(data_config.paper_min_volume))}
        )
    h4 = _fetch_history(
        adapter,
        symbol,
        Timeframe.H4,
        data_config.h4_count,
        page_size=data_config.page_size,
        min_coverage=min_coverage,
    )
    m15 = _fetch_history(
        adapter,
        symbol,
        Timeframe.M15,
        data_config.m15_count,
        page_size=data_config.page_size,
        min_coverage=min_coverage,
    )
    m5 = _fetch_history(
        adapter,
        symbol,
        Timeframe.M5,
        data_config.m5_count,
        page_size=data_config.page_size,
        min_coverage=min_coverage,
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
        h4=h4,
        m15=m15,
        m5=m5,
        spread=spread,
        commission_per_lot=spec.commission_per_lot,
    )


def fetch_dataset(
    adapter,
    data_configs: Sequence[LiveDataConfig],
    *,
    dataset_ref: Optional[str] = None,
    min_coverage: float = 0.0,
) -> MarketDataset:
    """Fetch a multi-symbol closed-candle dataset from one market-data adapter."""
    configs = tuple(data_configs)
    if not configs:
        raise ValueError("at least one LiveDataConfig is required")
    items = tuple(
        fetch_symbol_data(adapter, config, min_coverage=min_coverage)
        for config in configs
    )
    ref = dataset_ref or (
        f"live:{adapter.venue.value}:"
        + ",".join(sorted(item.symbol for item in items))
    )
    return MarketDataset(items, dataset_ref=ref)


def run_live_paper_session(
    adapter,
    data_configs: Sequence[LiveDataConfig],
    config: Optional[BacktestConfig] = None,
    *,
    session_id: Optional[str] = None,
    log: Optional[ForwardLog] = None,
    dataset_ref: Optional[str] = None,
) -> LiveSessionResult:
    """Fetch live closed candles then replay them through the paper engine.

    Read-only: the adapter is only asked for specs, closed candles and tickers.
    All analysis/risk/fill decisions stay inside the deterministic
    ``run_paper_session`` core.
    """
    cfg = config or BacktestConfig()
    dataset = fetch_dataset(adapter, data_configs, dataset_ref=dataset_ref)
    result = run_paper_session(
        dataset, cfg, session_id=session_id, log=log
    )
    return LiveSessionResult(
        dataset=dataset, result=result, snapshot=result.snapshot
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
