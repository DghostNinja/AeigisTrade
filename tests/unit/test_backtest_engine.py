from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from aeigis.backtest import run_backtest
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.contracts.enums import Timeframe
from tests.unit.backtest_fixtures import (
    GAP_ROWS,
    LOSS_ROWS,
    OPEN_ROWS,
    WIN_ROWS,
    signal_config,
    signal_dataset,
)

UTC = timezone.utc
CUTOFF = datetime(2026, 6, 1, 11, 50, tzinfo=UTC)


def test_hand_computed_win_with_take_profit() -> None:
    result = run_backtest(signal_dataset(m5_rows=WIN_ROWS), signal_config())
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.exit_reason == "TP"
    assert trade.entry_price == Decimal("1.1070")
    assert trade.exit_price == Decimal("1.12700")
    assert trade.volume == Decimal("0.06")
    assert trade.net_pnl == Decimal("120.000")
    assert trade.r_multiple == 2.5
    assert result.final_balance == Decimal("10120.000")
    assert result.rejected == ()


def test_hand_computed_loss_with_stop_loss() -> None:
    result = run_backtest(signal_dataset(m5_rows=LOSS_ROWS), signal_config())
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.exit_reason == "SL"
    assert trade.gap_fill is False
    assert trade.exit_price == Decimal("1.0990")
    assert trade.net_pnl == Decimal("-48.000")
    assert trade.r_multiple == -1.0
    assert result.final_balance == Decimal("9952.000")


def test_gap_fill_is_worse_than_stop_level() -> None:
    result = run_backtest(signal_dataset(m5_rows=GAP_ROWS), signal_config())
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.exit_reason == "SL"
    assert trade.gap_fill is True
    assert trade.raw_exit_price == Decimal("1.0900")
    assert trade.exit_price == Decimal("1.0900")
    assert trade.net_pnl == Decimal("-102.000")


def test_costs_reduce_pnl_versus_cost_free_run() -> None:
    free = run_backtest(signal_dataset(m5_rows=WIN_ROWS), signal_config())
    costly = run_backtest(
        signal_dataset(m5_rows=WIN_ROWS),
        signal_config(
            execution=signal_config().execution.model_copy(
                update={
                    "slippage_per_side": Decimal("0.0001"),
                    "spread_overrides": {"EUR/USD": Decimal("0.0002")},
                    "commission_overrides": {"EUR/USD": Decimal("5")},
                }
            )
        ),
    )
    assert costly.trades[0].net_pnl < free.trades[0].net_pnl
    assert costly.trades[0].entry_commission > 0
    assert costly.trades[0].spread_slippage_cost > 0


def test_risk_rejection_prevents_fill() -> None:
    result = run_backtest(
        signal_dataset(m5_rows=WIN_ROWS), signal_config(kill_switch=True)
    )
    assert result.trades == ()
    assert len(result.rejected) == 1
    assert "kill_switch" in result.rejected[0].failed_checks
    assert result.final_balance == result.initial_balance


def test_concurrency_limit_is_enforced_across_a_run() -> None:
    from tests.unit.backtest_fixtures import multi_signal_dataset

    dataset = multi_signal_dataset(("EUR/USD", "GBP/USD", "USD/JPY"))
    result = run_backtest(dataset, signal_config())
    assert len(result.trades) == 2
    assert len(result.rejected) == 1
    assert "max_concurrent" in result.rejected[0].failed_checks
    assert {trade.symbol for trade in result.trades} == {"EUR/USD", "GBP/USD"}


def test_partial_fill_reduces_volume_and_pnl() -> None:
    execution = signal_config().execution.model_copy(
        update={"partial_fill_fraction": Decimal("0.5")}
    )
    result = run_backtest(
        signal_dataset(m5_rows=WIN_ROWS),
        signal_config(execution=execution),
    )
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.volume == Decimal("0.03")
    assert trade.net_pnl == Decimal("60.000")
    assert trade.r_multiple == 2.5


def _signature(result, cutoff: datetime):
    entries = tuple(
        (
            trade.entry_time,
            trade.symbol,
            trade.side.value,
            str(trade.entry_price),
            str(trade.stop_loss),
            str(trade.take_profit),
            str(trade.volume),
        )
        for trade in result.trades
        if trade.entry_time <= cutoff
    )
    rejected = tuple(
        (
            item.time,
            item.symbol,
            str(item.entry_price),
            item.failed_checks,
        )
        for item in result.rejected
        if item.time <= cutoff
    )
    return entries, rejected


def test_truncating_future_candles_does_not_change_past_decisions() -> None:
    dataset = signal_dataset(m5_rows=OPEN_ROWS)
    full = run_backtest(dataset, signal_config())
    truncated = run_backtest(
        dataset.slice(dataset.data_start, CUTOFF), signal_config()
    )
    assert _signature(full, CUTOFF) == _signature(truncated, CUTOFF)
    assert _signature(full, CUTOFF)[0]  # at least one decision up to the cutoff


def _inject_future(dataset: MarketDataset, cutoff: datetime) -> MarketDataset:
    def modify(candle):
        if candle.open_time <= cutoff:
            return candle
        return candle.model_copy(
            update={
                "open": candle.open * 10,
                "high": candle.high * 10,
                "low": candle.low * 10,
                "close": candle.close * 10,
            }
        )

    items = []
    for item in dataset.symbols:
        items.append(
            SymbolData(
                symbol=item.symbol,
                venue=item.venue,
                spec=item.spec,
                h4=tuple(modify(c) for c in item.h4),
                m15=tuple(modify(c) for c in item.m15),
                m5=tuple(modify(c) for c in item.m5),
                spread=item.spread,
                commission_per_lot=item.commission_per_lot,
            )
        )
    return MarketDataset(tuple(items), dataset_ref=dataset.dataset_ref)


def test_injecting_future_data_does_not_change_past_decisions() -> None:
    dataset = signal_dataset(m5_rows=OPEN_ROWS)
    baseline = run_backtest(dataset, signal_config())
    injected = run_backtest(_inject_future(dataset, CUTOFF), signal_config())
    assert _signature(baseline, CUTOFF) == _signature(injected, CUTOFF)


def test_equity_curve_tracks_balance_and_floating_pnl() -> None:
    result = run_backtest(signal_dataset(m5_rows=OPEN_ROWS), signal_config())
    assert result.equity_curve
    assert result.equity_curve[-1].open_positions == 0
    assert result.equity_curve[-1].equity == result.final_balance
    assert any(point.open_positions == 1 for point in result.equity_curve)


def test_exposure_limit_is_enforced_across_a_run() -> None:
    config = signal_config()
    tight_risk = config.risk.model_copy(
        update={"max_total_exposure_pct": Decimal("1")}
    )
    result = run_backtest(
        signal_dataset(m5_rows=WIN_ROWS),
        signal_config(risk=tight_risk),
    )
    assert result.trades == ()
    assert len(result.rejected) == 1
    assert "max_exposure" in result.rejected[0].failed_checks
