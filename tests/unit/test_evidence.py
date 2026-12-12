"""Offline tests for the continuous forward PAPER evidence accumulator.

No network is used: a scripted adapter serves the recorded fixture candles and
is advanced between cycles to prove evaluation recording, paper-trade tracking,
dedupe, reporting and graceful market-closed handling.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from aeigis.adapters.errors import DataUnavailableError
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.market import Ticker
from aeigis.evidence import (
    EvidenceRecorder,
    EvidenceStore,
    build_report,
    format_report,
)
from tests.unit.backtest_fixtures import (
    WIN_ROWS,
    signal_config,
    signal_dataset,
)

UTC = timezone.utc
_SERIES = {Timeframe.H4: "h4", Timeframe.M15: "m15", Timeframe.M5: "m5"}


class ScriptedAdapter:
    """Offline adapter that serves a mutable recorded dataset."""

    def __init__(self, item) -> None:
        self.venue = item.venue
        self.item = item
        self.error = None

    def get_symbol_spec(self, symbol: str):
        if self.error is not None:
            raise self.error
        return self.item.spec

    def get_ticker(self, symbol: str) -> Ticker:
        if self.error is not None:
            raise self.error
        last = self.item.m5[-1].close
        return Ticker(
            symbol=symbol,
            venue=self.venue,
            bid=last,
            ask=last + Decimal("0.0002"),
            last=last,
            timestamp=self.item.m5[-1].close_time,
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
        if self.error is not None:
            raise self.error
        series = list(getattr(self.item, _SERIES[timeframe]))
        if start is not None:
            series = [candle for candle in series if candle.open_time >= start]
        if end is not None:
            series = [candle for candle in series if candle.open_time < end]
        if not include_forming:
            series = [candle for candle in series if candle.is_closed]
        if not series:
            raise DataUnavailableError("no candles available")
        return series[-count:] if count else series


def _item_with_m5(item, m5):
    return replace(item, m5=tuple(m5))


def _recorder(
    tmp_path, adapter, *, now=None, interval=300, ignore_market_gate=False
):
    store = EvidenceStore(str(tmp_path / "evidence.db"))
    recorder = EvidenceRecorder(
        adapter,
        store=store,
        watchlist=(adapter.item.symbol,),
        config=signal_config(),
        interval=interval,
        ignore_market_gate=ignore_market_gate,
        now_fn=now or (lambda: adapter.item.m5[-1].close_time),
    )
    return recorder, store


def test_evaluation_recording_captures_decision_and_levels(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = _item_with_m5(dataset.symbols[0], dataset.symbols[0].m5[:4])
    adapter = ScriptedAdapter(item)
    recorder, store = _recorder(tmp_path, adapter)

    results = recorder.run_once()

    assert len(results) == 1
    assert results[0].status == "TRADE"
    assert results[0].opened == 1

    evals = store.evaluations()
    assert len(evals) == 1
    row = evals[0]
    assert row["symbol"] == "EUR/USD"
    assert row["timeframe"] == "M15"
    assert row["setup_found"] == 1
    assert row["decision"] == "TRADE"
    assert row["reason"] == "risk approved; paper trade opened"
    assert row["entry_price"] == "1.1070"
    assert row["stop_loss"] == "1.0990"
    assert row["take_profit"] == "1.12700"
    assert Decimal(row["size"]) == Decimal("0.06")
    assert Decimal(row["planned_r"]) == Decimal("2.5")
    store.close()


def test_paper_trade_opens_tracks_and_closes_on_fixture_candles(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    recorder, store = _recorder(tmp_path, adapter)

    first = recorder.run_once()
    assert first[0].opened == 1
    assert len(store.open_trades()) == 1
    assert store.closed_trades() == []

    adapter.item = item  # expose the next closed M5 bar that hits the target
    second = recorder.run_once()
    assert second[0].closed == 1
    assert store.open_trades() == []
    closed = store.closed_trades()
    assert len(closed) == 1
    assert closed[0]["status"] == "CLOSED"
    assert closed[0]["exit_reason"] == "TP"
    assert Decimal(closed[0]["net_pnl"]) > 0
    assert closed[0]["r_multiple"] == pytest.approx(2.4146, rel=1e-3)
    store.close()


def test_repeated_cycles_dedupe_setup_and_evaluations(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    recorder, store = _recorder(tmp_path, adapter)

    recorder.run_once()
    recorder.run_once()

    assert len(store.all_trades()) == 1
    assert len(store.open_trades()) == 1
    evals = store.evaluations()
    assert len(evals) == 1  # (symbol, timeframe, as_of) is idempotent
    assert store.counts()["paper_trades"] == 1
    store.close()


def test_report_aggregates_metrics_and_breakdowns(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    recorder, store = _recorder(tmp_path, adapter)
    recorder.run_once()
    adapter.item = item
    recorder.run_once()

    report = build_report(store, initial_balance=Decimal("10000"))

    assert report["evaluations"] >= 2
    assert report["setups"] >= 1
    assert report["decisions"]["TRADE"] == 1
    assert report["paper_trades"] == {"total": 1, "open": 0, "closed": 1}
    assert report["metrics"]["total_trades"] == 1
    assert report["metrics"]["wins"] == 1
    assert report["metrics"]["win_rate"] == 1.0
    assert report["metrics"]["avg_r"] == pytest.approx(2.4146, rel=1e-3)
    assert report["net_after_swap"] == report["metrics"]["net_pnl"]
    assert "EUR/USD" in report["breakdown"]["by_symbol"]
    assert report["breakdown"]["by_symbol"]["EUR/USD"]["trades"] == 1
    assert report["breakdown"]["by_session"]
    assert report["breakdown"]["by_setup"]
    text = format_report(report)
    assert "Aeigis forward PAPER evidence report" in text
    assert "net after swap" in text
    store.close()


def test_market_closed_is_graceful_and_recorded(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    fixed = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    recorder, store = _recorder(tmp_path, adapter, now=lambda: fixed)
    adapter.error = DataUnavailableError("MarketIsClosed")

    results = recorder.run_once()

    assert len(results) == 1
    assert results[0].status == "MARKET_CLOSED"
    assert results[0].decision == "NO_TRADE"
    evals = store.evaluations()
    assert len(evals) == 1
    assert evals[0]["decision"] == "NO_TRADE"
    assert evals[0]["reason"].startswith("market_closed")
    assert store.all_trades() == []
    store.close()


def test_saturday_timestamp_records_no_trade_and_opens_nothing(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    saturday = datetime(2026, 6, 6, 12, 0, tzinfo=UTC)
    recorder, store = _recorder(tmp_path, adapter, now=lambda: saturday)

    results = recorder.run_once()

    assert len(results) == 1
    assert results[0].status == "MARKET_CLOSED"
    assert results[0].decision == "NO_TRADE"
    assert results[0].opened == 0
    assert store.all_trades() == []
    evals = store.evaluations()
    assert len(evals) == 1
    assert evals[0]["decision"] == "NO_TRADE"
    assert evals[0]["reason"].startswith("market closed")
    store.close()


def test_stale_data_on_open_market_records_no_trade(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    monday_afternoon = datetime(2026, 6, 1, 16, 0, tzinfo=UTC)
    recorder, store = _recorder(
        tmp_path, adapter, now=lambda: monday_afternoon
    )

    results = recorder.run_once()

    assert results[0].status == "STALE_DATA"
    assert results[0].decision == "NO_TRADE"
    assert results[0].opened == 0
    assert store.all_trades() == []
    evals = store.evaluations()
    assert len(evals) == 1
    assert evals[0]["decision"] == "NO_TRADE"
    assert evals[0]["reason"].startswith("stale data")
    store.close()


def test_force_ignore_market_gate_allows_weekend_experiment(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    saturday = datetime(2026, 6, 6, 12, 0, tzinfo=UTC)
    recorder, store = _recorder(
        tmp_path,
        adapter,
        now=lambda: saturday,
        ignore_market_gate=True,
    )

    results = recorder.run_once()

    assert results[0].status == "TRADE"
    assert results[0].opened == 1
    assert len(store.open_trades()) == 1
    assert all(
        row["reason"] != "market closed" for row in store.evaluations()
    )
    store.close()


def test_generic_data_error_is_graceful(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    fixed = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    recorder, store = _recorder(tmp_path, adapter, now=lambda: fixed)
    adapter.error = OSError("socket reset")

    results = recorder.run_once()

    assert results[0].status == "DATA_ERROR"
    assert store.counts()["evaluations"] == 1
    assert store.all_trades() == []
    store.close()


def test_cli_report_works_without_network(tmp_path, capsys) -> None:
    from aeigis.evidence.cli import main

    db = str(tmp_path / "empty.db")
    assert main(["--report", "--db", db]) == 0
    out = capsys.readouterr().out
    assert "Aeigis forward PAPER evidence report" in out
    assert "paper trades" in out


def test_run_forever_does_not_crash_on_data_errors(tmp_path) -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    item = dataset.symbols[0]
    adapter = ScriptedAdapter(_item_with_m5(item, item.m5[:4]))
    fixed = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    recorder, store = _recorder(tmp_path, adapter, now=lambda: fixed)
    adapter.error = DataUnavailableError("MarketIsClosed")

    results = recorder.run_forever(interval=1, max_cycles=3)

    assert len(results) == 1
    assert results[0].status == "MARKET_CLOSED"
    store.close()
