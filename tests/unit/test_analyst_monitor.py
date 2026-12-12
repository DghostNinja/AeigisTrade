"""Live monitor with a fake adapter and notifier (no network)."""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from aeigis.adapters.errors import DataUnavailableError
from aeigis.analyst.config import AnalystConfig, WatchItem
from aeigis.analyst.dedupe import DedupeStore
from aeigis.analyst.journal import AnalystJournal
from aeigis.analyst.monitor import AnalystMonitor
from aeigis.analyst.notify import NotificationResult
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.forward.store import ForwardLog
from tests.unit.backtest_fixtures import ENTRY_CLOSE, signal_dataset
from tests.unit.risk_fixtures import make_spec
from tests.unit.smc_fixtures import cfg

SERIES = {"H4": "h4", "M15": "m15", "M5": "m5"}


class FakeAdapter:
    venue = Venue.DERIV

    def __init__(self, item, *, fail_candles: bool = False) -> None:
        self.item = item
        self.fail_candles = fail_candles
        self.candle_calls: list[Timeframe] = []

    def get_symbol_spec(self, symbol: str):
        return make_spec(symbol=symbol, venue=Venue.DERIV)

    def get_candles(
        self,
        symbol: str,
        timeframe: Timeframe,
        *,
        count: int | None = None,
        start=None,
        end=None,
        include_forming: bool = True,
    ):
        self.candle_calls.append(timeframe)
        if self.fail_candles:
            raise DataUnavailableError("venue down")
        series = list(getattr(self.item, SERIES[timeframe.value]))
        return series[-count:] if count else series

    def get_ticker(self, symbol: str):
        raise DataUnavailableError("no ticker")


class FakeNotifier:
    name = "fake"

    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, text: str) -> NotificationResult:
        self.sent.append(text)
        return NotificationResult(self.name, True, "ok")


def make_monitor(tmp_path, *, item, now=ENTRY_CLOSE, fail_candles=False):
    config = AnalystConfig(
        watchlist=(WatchItem("EUR/USD", "EUR/USD", "EUR/USD"),),
        state_dir=str(tmp_path),
        context_db_path=None,
    )
    notifier = FakeNotifier()
    monitor = AnalystMonitor(
        config,
        adapter=FakeAdapter(item, fail_candles=fail_candles),
        notifier=notifier,
        dedupe=DedupeStore(config.dedupe_path),
        journal=AnalystJournal(config.journal_db_path),
        smc_config=cfg(),
        now_fn=lambda: now,
    )
    return monitor, notifier, config


def test_monitor_sends_once_and_journals_paper_signal(tmp_path) -> None:
    item = signal_dataset().symbols[0]
    monitor, notifier, config = make_monitor(tmp_path, item=item)

    first = monitor.run_once()
    assert first[0].status == "SENT"
    assert first[0].plan is not None
    assert len(notifier.sent) == 1
    assert "EUR/USD" in notifier.sent[0]
    assert "not an execution confirmation" in notifier.sent[0]

    second = monitor.run_once()
    assert second[0].status == "DUPLICATE"
    assert len(notifier.sent) == 1

    with ForwardLog(config.journal_db_path) as log:
        counts = log.counts("analyst-paper:EUR/USD")
    assert counts["signals"] == 1
    assert counts["trades"] == 0


def test_monitor_skips_stale_data(tmp_path) -> None:
    item = signal_dataset().symbols[0]
    monitor, notifier, _ = make_monitor(
        tmp_path, item=item, now=ENTRY_CLOSE + timedelta(hours=5)
    )
    results = monitor.run_once()
    assert results[0].status == "NO_TRADE"
    assert "stale" in results[0].detail
    assert notifier.sent == []


def test_monitor_suppressed_when_market_closed(tmp_path) -> None:
    item = signal_dataset().symbols[0]
    # ENTRY_CLOSE + 5 days is Saturday 2026-06-06, inside the forex weekend.
    monitor, notifier, _ = make_monitor(
        tmp_path, item=item, now=ENTRY_CLOSE + timedelta(days=5)
    )
    results = monitor.run_once()
    assert results[0].status == "NO_TRADE"
    assert "market closed" in results[0].detail
    assert "weekend" in results[0].detail
    assert notifier.sent == []


def test_monitor_survives_adapter_failure(tmp_path) -> None:
    item = signal_dataset().symbols[0]
    monitor, notifier, _ = make_monitor(
        tmp_path, item=item, fail_candles=True
    )
    results = monitor.run_once()
    assert results[0].status == "ERROR"
    assert notifier.sent == []


def test_symbol_filter_accepts_display_name(tmp_path) -> None:
    item = signal_dataset().symbols[0]
    monitor, _, _ = make_monitor(tmp_path, item=item)
    results = monitor.run_once(["EUR/USD"])
    assert results[0].status == "SENT"


def test_symbol_outside_watchlist_is_monitored_for_the_run(tmp_path) -> None:
    item = signal_dataset().symbols[0]
    monitor, notifier, _ = make_monitor(tmp_path, item=item)
    results = monitor.run_once(["EUR/USD"])
    assert results and len(notifier.sent) == 1
    assert notifier.sent[0].startswith("<b>EUR/USD")
