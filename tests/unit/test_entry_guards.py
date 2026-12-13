"""Guards against unexecutable and duplicated entries.

Two defects were found in a 30 day replay of the tradeable preset: 20 percent of
trades were opened with the stop already at the entry price (dead on arrival),
and one structural idea was opened up to three times in a row on the same symbol
because every re-detection produced a new setup id.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from aeigis.backtest.engine import run_backtest
from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.market import SymbolSpec
from aeigis.contracts.timestamps import ensure_utc, now_utc
from aeigis.risk.engine import MIN_STOP_TICKS, evaluate
from aeigis.risk.models import RiskRequest
from tests.unit.backtest_fixtures import LOSS_ROWS, WIN_ROWS, signal_config, signal_dataset

TICK = Decimal("0.00001")
SYMBOL = "frxEURGBP"


def _spec() -> SymbolSpec:
    return SymbolSpec(
        symbol=SYMBOL,
        venue=Venue.DERIV,
        base_asset="EUR",
        quote_asset="GBP",
        contract_size=Decimal("100000"),
        tick_size=TICK,
        tick_value=Decimal("1"),
        currency="USD",
        min_volume=Decimal("0.01"),
        volume_step=Decimal("0.01"),
        specs_verified_at=now_utc(),
    )


def _request(entry: Decimal, stop: Decimal) -> RiskRequest:
    moment = now_utc()
    return RiskRequest(
        symbol=SYMBOL,
        venue=Venue.DERIV,
        side=Side.LONG,
        entry_price=entry,
        stop_loss=stop,
        take_profit=entry + Decimal("0.0030"),
        spec=_spec(),
        equity=Decimal("10000"),
        balance=Decimal("10000"),
        free_margin=Decimal("10000"),
        session_time=moment - timedelta(minutes=5),
        market_data_time=moment - timedelta(minutes=4),
    )


def _failed(request: RiskRequest) -> set[str]:
    decision = evaluate(request)
    return {check.check_id for check in decision.failed_checks}


def test_stop_at_entry_is_rejected() -> None:
    failed = _failed(_request(Decimal("0.84000"), Decimal("0.84000")))
    assert "stop_distance" in failed


def test_stop_below_minimum_distance_is_rejected() -> None:
    inside = TICK * (MIN_STOP_TICKS - 1)
    failed = _failed(_request(Decimal("0.84000"), Decimal("0.84000") - inside))
    assert "stop_distance" in failed


def test_stop_at_or_beyond_minimum_distance_passes_that_check() -> None:
    at_limit = TICK * MIN_STOP_TICKS
    failed = _failed(_request(Decimal("0.84000"), Decimal("0.84000") - at_limit))
    assert "stop_distance" not in failed


def _assert_one_position_per_symbol(result) -> None:
    by_symbol: dict[str, list[tuple]] = {}
    for trade in result.trades:
        by_symbol.setdefault(trade.symbol, []).append(
            (ensure_utc(trade.entry_time), ensure_utc(trade.exit_time))
        )
    for symbol, spans in by_symbol.items():
        spans.sort()
        for previous, current in zip(spans, spans[1:]):
            assert current[0] >= previous[1], (
                f"{symbol} had overlapping positions: {previous} and {current}"
            )


def test_backtest_never_stacks_a_second_position_on_an_open_symbol() -> None:
    result = run_backtest(signal_dataset(m5_rows=WIN_ROWS), signal_config())
    _assert_one_position_per_symbol(result)


def test_backtest_never_stacks_on_a_losing_run_either() -> None:
    result = run_backtest(signal_dataset(m5_rows=LOSS_ROWS), signal_config())
    _assert_one_position_per_symbol(result)


def test_no_trade_is_opened_with_a_zero_distance_stop() -> None:
    result = run_backtest(signal_dataset(m5_rows=WIN_ROWS), signal_config())
    for trade in result.trades:
        assert abs(trade.stop_loss - trade.entry_price) >= MIN_STOP_TICKS * TICK
