"""Deriv-informed live paper wrapper tests (Phase 9).

These tests use an offline adapter shaped like ``DerivAdapter`` (market-data
methods only) plus execution traps. They prove that:

* deep history is paged, de-duplicated and alignment-cleaned without fabricating
  candles;
* multi-symbol live paper sessions reuse the deterministic paper core;
* the paper runner never calls any execution method;
* Deriv's ``volume=0`` candles behave identically to nonzero-volume candles;
* staggered symbol start times do not crash risk assembly.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from aeigis.adapters.errors import DataUnavailableError
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Candle, Ticker
from aeigis.data.validation import IssueStatus, validate_candle
from aeigis.forward import (
    LiveDataConfig,
    fetch_symbol_data,
    run_live_paper_session,
    run_paper_session,
)
from tests.unit.backtest_fixtures import (
    WIN_ROWS,
    multi_signal_dataset,
    signal_config,
    signal_dataset,
)
from tests.unit.risk_fixtures import make_spec

UTC = timezone.utc
_SERIES = {Timeframe.H4: "h4", Timeframe.M15: "m15", Timeframe.M5: "m5"}


class DatasetMarketAdapter:
    """Offline Deriv-shaped adapter that traps any execution attempt."""

    venue = Venue.DERIV

    def __init__(self, dataset: MarketDataset, *, spread: Decimal = Decimal("0.0002")) -> None:
        self.dataset = dataset
        self.spread = spread
        self.calls: list[tuple] = []
        self.execution_calls: list[str] = []

    def get_symbol_spec(self, symbol: str):
        self.calls.append(("get_symbol_spec", symbol))
        spec = self.dataset.by_symbol[symbol].spec
        if spec.venue is not Venue.DERIV:
            spec = spec.model_copy(update={"venue": Venue.DERIV})
        return spec

    def get_ticker(self, symbol: str) -> Ticker:
        self.calls.append(("get_ticker", symbol))
        item = self.dataset.by_symbol[symbol]
        last = item.m5[-1].close
        return Ticker(
            symbol=symbol,
            venue=self.venue,
            bid=last,
            ask=last + self.spread,
            last=last + self.spread / 2,
            timestamp=item.m5[-1].close_time,
        )

    def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        count: int | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        include_forming: bool = True,
    ):
        self.calls.append(("get_candles", symbol, timeframe, count, end))
        series = list(getattr(self.dataset.by_symbol[symbol], _SERIES[timeframe]))
        if end is not None:
            series = [candle for candle in series if candle.open_time < end]
        if start is not None:
            series = [candle for candle in series if candle.open_time >= start]
        if not include_forming:
            series = [candle for candle in series if candle.is_closed]
        if not series:
            raise DataUnavailableError("no candles")
        if not include_forming:
            series = [candle for candle in series if candle.is_closed]
        if series and series[0].venue is not Venue.DERIV:
            series = [
                candle.model_copy(update={"venue": Venue.DERIV}) for candle in series
            ]
        return series[-count:] if count else series

    # ----------------------------------------------------- execution traps
    def submit(self, *args, **kwargs):
        self.execution_calls.append("submit")
        raise AssertionError("paper runner must never submit an order")

    def submit_order(self, *args, **kwargs):
        self.execution_calls.append("submit_order")
        raise AssertionError("paper runner must never submit an order")

    def cancel(self, *args, **kwargs):
        self.execution_calls.append("cancel")
        raise AssertionError("paper runner must never cancel an order")

    def close_position(self, *args, **kwargs):
        self.execution_calls.append("close_position")
        raise AssertionError("paper runner must never close a position")


def _synthetic_series(
    symbol: str,
    timeframe: Timeframe,
    count: int,
    *,
    start: datetime,
    volume: float = 0.0,
) -> tuple[Candle, ...]:
    candles = []
    price = Decimal("1.1000")
    for index in range(count):
        open_time = start + timeframe.duration * index
        candles.append(
            Candle(
                symbol=symbol,
                venue=Venue.DERIV,
                timeframe=timeframe,
                open_time=open_time,
                open=price,
                high=price + Decimal("0.0010"),
                low=price - Decimal("0.0010"),
                close=price + Decimal("0.0002"),
                volume=volume,
                is_closed=True,
            )
        )
    return tuple(candles)


def _synthetic_dataset(count_m5: int = 27, *, volume: float = 0.0) -> MarketDataset:
    symbol = "EUR/USD"
    start = datetime(2026, 12, 1, tzinfo=UTC)
    spec = make_spec(
        symbol=symbol,
        venue=Venue.DERIV,
        min_volume=Decimal("0.01"),
        volume_step=Decimal("0.01"),
        tick_size=Decimal("0.00001"),
        tick_value=Decimal("0.00001"),
        contract_size=Decimal("1"),
    )
    item = SymbolData(
        symbol=symbol,
        venue=Venue.DERIV,
        spec=spec,
        h4=_synthetic_series(symbol, Timeframe.H4, 8, start=start, volume=volume),
        m15=_synthetic_series(symbol, Timeframe.M15, 12, start=start, volume=volume),
        m5=_synthetic_series(symbol, Timeframe.M5, count_m5, start=start, volume=volume),
        spread=Decimal("0.0002"),
    )
    return MarketDataset((item,), dataset_ref="synthetic")


# --------------------------------------------------------------------------- #
# Paginated deep history
# --------------------------------------------------------------------------- #
def test_fetch_history_paginates_cleans_and_preserves_depth() -> None:
    dataset = _synthetic_dataset(count_m5=27)
    adapter = DatasetMarketAdapter(dataset)
    config = LiveDataConfig(
        symbol="EUR/USD",
        venue=Venue.DERIV,
        h4_count=8,
        m15_count=12,
        m5_count=27,
        page_size=10,
        paper_min_volume=Decimal("0.01"),
    )
    item = fetch_symbol_data(adapter, config)

    assert len(item.m5) == 27
    assert len(item.h4) == 8
    assert len(item.m15) == 12
    assert all(candle.is_closed for candle in (*item.h4, *item.m15, *item.m5))
    assert all(candle.volume == 0.0 for candle in item.m5)
    assert item.spec.min_volume == Decimal("0.01")
    pages = [call for call in adapter.calls if call[0] == "get_candles"]
    assert len(pages) > 1  # paging was actually exercised
    times = [candle.open_time for candle in item.m5]
    assert times == sorted(times)
    assert len(times) == len(set(times))


def test_fetch_history_drops_unaligned_page_boundary_candle() -> None:
    dataset = _synthetic_dataset(count_m5=12)
    item = dataset.symbols[0]
    unaligned = item.m5[0].model_copy(
        update={"open_time": item.m5[0].open_time + timedelta(seconds=30)}
    )
    shifted = MarketDataset(
        (
            SymbolData(
                symbol=item.symbol,
                venue=item.venue,
                spec=item.spec,
                h4=item.h4,
                m15=item.m15,
                m5=(unaligned, *item.m5[1:]),
                spread=item.spread,
            ),
        ),
        dataset_ref="unaligned",
    )
    adapter = DatasetMarketAdapter(shifted)
    fetched = fetch_symbol_data(
        adapter,
        LiveDataConfig(
            symbol=item.symbol,
            venue=Venue.DERIV,
            h4_count=8,
            m15_count=12,
            m5_count=12,
            page_size=5,
        ),
    )
    assert all(
        int(candle.open_time.timestamp()) % Timeframe.M5.seconds == 0
        for candle in fetched.m5
    )
    assert unaligned.open_time not in {candle.open_time for candle in fetched.m5}


# --------------------------------------------------------------------------- #
# Live paper session + execution-call guard
# --------------------------------------------------------------------------- #
def test_live_paper_session_no_execution_calls_and_matches_core() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    adapter = DatasetMarketAdapter(dataset, spread=Decimal("0.0002"))
    config = LiveDataConfig(
        symbol="EUR/USD",
        venue=Venue.DERIV,
        h4_count=500,
        m15_count=500,
        m5_count=500,
    )
    session = run_live_paper_session(
        adapter, [config], signal_config(), session_id="live-no-exec"
    )

    assert adapter.execution_calls == []
    assert session.dataset.symbols[0].venue is Venue.DERIV
    assert len(session.result.trades) == 1
    trade = session.result.trades[0]
    assert trade.net_pnl == Decimal("118.800")  # live 0.0002 spread applied
    assert trade.spread == Decimal("0.0002")
    assert trade.spread_slippage_cost > 0
    assert session.result.metadata["mode"] == "PAPER"
    # Only market-data methods were touched.
    assert {call[0] for call in adapter.calls} == {
        "get_symbol_spec",
        "get_candles",
        "get_ticker",
    }


def test_live_paper_session_multi_symbol_no_execution_calls() -> None:
    dataset = multi_signal_dataset(("EUR/USD", "GBP/USD"))
    adapter = DatasetMarketAdapter(dataset, spread=Decimal("0.0002"))
    configs = [
        LiveDataConfig(symbol=symbol, venue=Venue.DERIV, h4_count=500, m15_count=500, m5_count=500)
        for symbol in ("EUR/USD", "GBP/USD")
    ]
    session = run_live_paper_session(
        adapter, configs, signal_config(), session_id="live-multi"
    )

    assert adapter.execution_calls == []
    assert {trade.symbol for trade in session.result.trades} == {"EUR/USD", "GBP/USD"}
    assert len(session.result.trades) == 2
    assert session.result.metadata["symbols"] == ("EUR/USD", "GBP/USD")


def test_staggered_symbol_start_does_not_crash_risk_assembly() -> None:
    dataset = multi_signal_dataset(("EUR/USD", "GBP/USD"))
    by_symbol = dataset.by_symbol
    gbp = by_symbol["GBP/USD"]
    trimmed = SymbolData(
        symbol=gbp.symbol,
        venue=gbp.venue,
        spec=gbp.spec,
        h4=gbp.h4,
        m15=gbp.m15,
        m5=gbp.m5[5:],  # GBP starts after EUR
        spread=gbp.spread,
    )
    staggered = MarketDataset(
        (by_symbol["EUR/USD"], trimmed), dataset_ref="staggered"
    )
    result = run_paper_session(staggered, signal_config(), session_id="staggered")
    assert result.signals  # EUR still evaluates while GBP has no mark yet
    assert any(trade.symbol == "EUR/USD" for trade in result.trades)


# --------------------------------------------------------------------------- #
# volume = 0
# --------------------------------------------------------------------------- #
def test_volume_zero_candles_are_valid_and_do_not_change_results() -> None:
    base = signal_dataset(m5_rows=WIN_ROWS)
    zero_items = []
    for item in base.symbols:
        zero_items.append(
            SymbolData(
                symbol=item.symbol,
                venue=item.venue,
                spec=item.spec,
                h4=tuple(c.model_copy(update={"volume": 0.0}) for c in item.h4),
                m15=tuple(c.model_copy(update={"volume": 0.0}) for c in item.m15),
                m5=tuple(c.model_copy(update={"volume": 0.0}) for c in item.m5),
                spread=item.spread,
                commission_per_lot=item.commission_per_lot,
            )
        )
    zero = MarketDataset(tuple(zero_items), dataset_ref="zero-volume")

    # A real Deriv-shaped volume-free candle passes validation unchanged.
    sample = _synthetic_series("EUR/USD", Timeframe.M5, 1, start=datetime(2026, 12, 1, tzinfo=UTC), volume=0.0)[0]
    sample_fails = [
        issue for issue in validate_candle(sample) if issue.status is IssueStatus.FAIL
    ]
    assert not sample_fails, [str(issue) for issue in sample_fails]

    reference = run_paper_session(base, signal_config(), session_id="volume-ref")
    result = run_paper_session(zero, signal_config(), session_id="volume-zero")
    assert result.trades == reference.trades
    assert result.snapshot.net_pnl == reference.snapshot.net_pnl
    assert result.trades[0].net_pnl == Decimal("120.000")
