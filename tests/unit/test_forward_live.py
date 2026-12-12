"""Live/poll wrapper separation and CCXT paper smoke test (Phase 7).

The deterministic core is covered in ``test_forward_engine.py``. These tests
prove the wrapper only fetches closed candles and feeds the engine, and that the
single real-network smoke test skips (never fails) on any connectivity error.
"""
from __future__ import annotations

from decimal import Decimal

import pytest
import requests

import aeigis.forward.live as live
from aeigis.adapters.errors import DataUnavailableError, RateLimitError, VenueRequestError
from aeigis.config.settings import Settings
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Ticker
from aeigis.forward import (
    AdapterNotConfigured,
    ForwardLog,
    LiveDataConfig,
    LivePaperRunner,
    build_adapter,
    fetch_symbol_data,
    run_live_paper_cycle,
)
from tests.unit.backtest_fixtures import (
    ENTRY_CLOSE,
    OPEN_ROWS,
    WIN_ROWS,
    make_spec,
    signal_config,
    signal_dataset,
)

_SERIES = {
    Timeframe.H4: "h4",
    Timeframe.M15: "m15",
    Timeframe.M5: "m5",
}


class FakeAdapter:
    """Offline adapter that returns a fixed recorded dataset."""

    def __init__(self, item, *, ticker=None, ticker_error=None) -> None:
        self.venue = item.venue
        self._item = item
        self._ticker = ticker
        self._ticker_error = ticker_error

    def get_symbol_spec(self, symbol: str):
        return self._item.spec

    def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        count: int | None = None,
        include_forming: bool = True,
    ):
        series = list(getattr(self._item, _SERIES[timeframe]))
        return series[-count:] if count else series

    def get_ticker(self, symbol: str) -> Ticker:
        if self._ticker_error is not None:
            raise self._ticker_error
        if self._ticker is not None:
            return self._ticker
        return Ticker(
            symbol=self._item.symbol,
            venue=self.venue,
            timestamp=ENTRY_CLOSE,
        )


def _fake(config=None, rows=WIN_ROWS, **kwargs):
    dataset = signal_dataset(m5_rows=rows)
    item = dataset.symbols[0]
    return dataset, item, FakeAdapter(item, **kwargs)


# --------------------------------------------------------------------------- #
# Adapter construction / fetch
# --------------------------------------------------------------------------- #
def test_build_adapter_rejects_unsupported_venue() -> None:
    with pytest.raises(AdapterNotConfigured):
        build_adapter(Venue.MT5, Settings())


def test_build_adapter_requires_oanda_credentials() -> None:
    with pytest.raises(AdapterNotConfigured):
        build_adapter(Venue.OANDA, Settings())


def test_build_adapter_requires_deriv_credentials() -> None:
    with pytest.raises(AdapterNotConfigured):
        build_adapter(Venue.DERIV, Settings())


def test_build_adapter_constructs_configured_adapters() -> None:
    oanda = build_adapter(
        Venue.OANDA,
        Settings(oanda_api_token="token", oanda_account_id="account"),
    )
    assert oanda.venue is Venue.OANDA
    deriv = build_adapter(
        Venue.DERIV,
        Settings(deriv_api_token="token", deriv_app_id="app"),
    )
    assert deriv.venue is Venue.DERIV


def test_build_adapter_constructs_ccxt_when_installed() -> None:
    pytest.importorskip("ccxt")
    from aeigis.adapters.ccxt import CcxtAdapter

    ccxt = build_adapter(Venue.CCXT, Settings(ccxt_exchange="binance"))
    assert isinstance(ccxt, CcxtAdapter)


def test_build_adapter_ccxt_missing_raises_install_hint(monkeypatch) -> None:
    monkeypatch.setattr("aeigis.adapters.ccxt.adapter.ccxt", None)
    with pytest.raises(AdapterNotConfigured, match=r"pip install -e \.\[ccxt\]"):
        build_adapter(Venue.CCXT, Settings(ccxt_exchange="binance"))


def test_fetch_symbol_data_uses_closed_candles_and_spec() -> None:
    _, item, adapter = _fake()
    fetched = fetch_symbol_data(
        adapter, LiveDataConfig(symbol=item.symbol, venue=item.venue)
    )
    assert fetched.symbol == item.symbol
    assert fetched.venue is item.venue
    assert fetched.h4 == item.h4
    assert fetched.m15 == item.m15
    assert fetched.m5 == item.m5
    assert all(candle.is_closed for candle in (*fetched.h4, *fetched.m15, *fetched.m5))
    assert fetched.spread is None  # no bid/ask and no typical spread -> unknown
    assert fetched.commission_per_lot == item.spec.commission_per_lot


def test_fetch_symbol_data_falls_back_to_typical_spread() -> None:
    dataset = signal_dataset(
        m5_rows=WIN_ROWS,
        spec=make_spec(symbol="EUR/USD", spread_typical=Decimal("0.0002")),
    )
    item = dataset.symbols[0]
    adapter = FakeAdapter(item, ticker_error=DataUnavailableError("no ticker"))
    fetched = fetch_symbol_data(
        adapter, LiveDataConfig(symbol=item.symbol, venue=item.venue)
    )
    assert fetched.spread == Decimal("0.0002")


def test_fetch_symbol_data_uses_ticker_spread_when_available() -> None:
    _, item, _ = _fake()
    ticker = Ticker(
        symbol=item.symbol,
        venue=item.venue,
        bid=Decimal("1.1069"),
        ask=Decimal("1.1071"),
        last=Decimal("1.1070"),
        timestamp=ENTRY_CLOSE,
    )
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = FakeAdapter(item, ticker=ticker)
    fetched = fetch_symbol_data(
        adapter, LiveDataConfig(symbol=item.symbol, venue=item.venue)
    )
    assert fetched.spread == Decimal("0.0002")


# --------------------------------------------------------------------------- #
# One-cycle wrapper and polling runner (offline, deterministic)
# --------------------------------------------------------------------------- #
def test_run_live_paper_cycle_matches_recorded_replay() -> None:
    _, item, adapter = _fake()
    result = run_live_paper_cycle(
        adapter,
        LiveDataConfig(symbol=item.symbol, venue=item.venue),
        signal_config(),
        session_id="live-fake",
    )

    assert result.dataset.symbols[0].symbol == item.symbol
    assert result.dataset.dataset_ref == f"live:{item.venue.value}:{item.symbol}"
    assert len(result.result.signals) == 1
    assert len(result.result.trades) == 1
    assert result.result.trades[0].net_pnl == Decimal("120.000")
    assert result.snapshot is result.result.snapshot
    assert result.snapshot.net_pnl == Decimal("120.000")


def test_polling_runner_bootstraps_and_advances_without_duplicates() -> None:
    _, item, adapter = _fake(rows=OPEN_ROWS)
    runner = LivePaperRunner(
        adapter,
        LiveDataConfig(symbol=item.symbol, venue=item.venue),
        signal_config(),
        session_id="runner",
        sleep=lambda _seconds: None,
    )

    with pytest.raises(RuntimeError):
        runner.result()

    first = runner.bootstrap()
    assert first.total_trades == 0
    assert first.open_positions == 1
    second = runner.poll_once()
    assert second.total_trades == 0
    assert second.open_positions == 1

    result = runner.result()
    assert len(result.signals) == 1
    assert result.trades == ()
    assert len(result.open_trades) == 1
    assert result.metadata["mode"] == "PAPER"


def test_polling_runner_run_loop_and_sleep() -> None:
    _, item, adapter = _fake(rows=WIN_ROWS)
    sleeps: list[float] = []
    runner = LivePaperRunner(
        adapter,
        LiveDataConfig(symbol=item.symbol, venue=item.venue),
        signal_config(),
        session_id="runner-loop",
        poll_interval_seconds=0.5,
        sleep=sleeps.append,
    )
    snapshot = runner.run(max_iterations=2)
    assert sleeps == [0.5, 0.5]
    assert snapshot.total_trades == 1
    assert snapshot.net_pnl == Decimal("120.000")


def test_polling_runner_generates_session_id_on_first_poll() -> None:
    _, item, adapter = _fake(rows=OPEN_ROWS)
    runner = LivePaperRunner(
        adapter,
        LiveDataConfig(symbol=item.symbol, venue=item.venue),
        signal_config(),
        sleep=lambda _seconds: None,
    )
    assert runner.session_id is None
    snapshot = runner.poll_once()  # bootstraps on first poll
    assert runner.session_id is not None
    assert runner.session_id.startswith(f"paper-live:{item.venue.value}:{item.symbol}:")
    assert snapshot.open_positions == 1


def test_live_cycle_and_runner_persist_to_forward_journal(tmp_path) -> None:
    _, item, adapter = _fake()
    config = LiveDataConfig(symbol=item.symbol, venue=item.venue)
    with ForwardLog(str(tmp_path / "live-cycle.db")) as log:
        cycle = run_live_paper_cycle(
            adapter, config, signal_config(), session_id="live-log", log=log
        )
        assert log.get_session("live-log")["status"] == "COMPLETED"
        assert log.counts("live-log")["trades"] == 1
        assert cycle.snapshot.net_pnl == Decimal("120.000")

    with ForwardLog(str(tmp_path / "live-runner.db")) as log:
        runner = LivePaperRunner(
            adapter,
            config,
            signal_config(),
            session_id="runner-log",
            sleep=lambda _seconds: None,
            log=log,
        )
        runner.bootstrap()
        assert log.get_session("runner-log") is not None
        assert log.counts("runner-log")["signals"] == 1


def test_live_cycle_finalizes_open_trade_into_journal(tmp_path) -> None:
    _, item, adapter = _fake(rows=OPEN_ROWS)
    config = LiveDataConfig(symbol=item.symbol, venue=item.venue)
    with ForwardLog(str(tmp_path / "live-open.db")) as log:
        run_live_paper_cycle(
            adapter, config, signal_config(), session_id="live-open", log=log
        )
        rows = log.get_trades("live-open")
        assert len(rows) == 1
        assert rows[0]["status"] == "CLOSED"
        assert rows[0]["exit_reason"] == "END_OF_DATA"
        assert log.get_session("live-open")["status"] == "COMPLETED"


# --------------------------------------------------------------------------- #
# Real CCXT smoke test: ONE paper cycle on recent BTC/USDT candles.
# Any transient/network failure must SKIP (never fail) the suite.
# --------------------------------------------------------------------------- #
_NETWORK_ERRORS = (
    AdapterNotConfigured,
    DataUnavailableError,
    RateLimitError,
    VenueRequestError,
    ConnectionError,
    TimeoutError,
    OSError,
    requests.RequestException,
)


@pytest.mark.integration
def test_live_ccxt_paper_cycle_smoke_skips_on_network_error() -> None:
    pytest.importorskip("ccxt")
    from aeigis.adapters.ccxt import CcxtAdapter

    try:
        adapter = CcxtAdapter("binance", max_retries=1, timeout_ms=15_000)
        cycle = run_live_paper_cycle(
            adapter,
            LiveDataConfig(
                symbol="BTC/USDT",
                venue=Venue.CCXT,
                h4_count=120,
                m15_count=200,
                m5_count=300,
            ),
        )
    except _NETWORK_ERRORS as exc:  # pragma: no cover - depends on connectivity
        pytest.skip(f"CCXT network unavailable: {type(exc).__name__}: {exc}")
    except Exception as exc:  # pragma: no cover - ccxt may wrap transport errors
        import ccxt

        if isinstance(exc, ccxt.NetworkError):
            pytest.skip(f"CCXT network unavailable: {type(exc).__name__}: {exc}")
        raise

    item = cycle.dataset.symbols[0]
    assert item.symbol == "BTC/USDT"
    assert item.venue is Venue.CCXT
    assert item.h4 and item.m15 and item.m5
    assert all(candle.is_closed for candle in (*item.h4, *item.m15, *item.m5))
    assert item.spec.tick_size > 0
    assert cycle.snapshot.initial_balance == Decimal("10000")
    assert cycle.snapshot.session_id.startswith("paper-live:CCXT:BTC/USDT:")
    assert cycle.result.metadata["mode"] == "PAPER"
    assert cycle.result.evaluations
    assert cycle.snapshot.open_positions == len(cycle.result.open_trades)
