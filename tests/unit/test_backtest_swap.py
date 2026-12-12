from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from aeigis.backtest import run_backtest
from aeigis.backtest.config import ExecutionConfig
from aeigis.backtest.execution import ExecutionModel, count_swap_rollovers
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.backtest.models import OpenTrade
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle
from tests.unit.backtest_fixtures import WIN_ROWS, signal_config, signal_dataset
from tests.unit.risk_fixtures import make_spec

UTC = timezone.utc
ZERO = Decimal("0")


def _trade(
    *, side: Side = Side.LONG, entry_time: datetime | None = None
) -> OpenTrade:
    moment = entry_time or datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    return OpenTrade(
        trade_id="T1",
        proposal_id="P1",
        setup_id="S1",
        symbol="EUR/USD",
        venue=Venue.OANDA,
        side=side,
        setup_timeframe=Timeframe.M15,
        volume=Decimal("0.1"),
        entry_price=Decimal("1.1000"),
        raw_entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
        entry_time=moment,
        entry_commission=ZERO,
        risk_amount=Decimal("50"),
        equity_at_entry=Decimal("10000"),
        session="LONDON",
        regime="TREND_UP",
        spread=ZERO,
        slippage=ZERO,
    )


def _model(**spec_overrides) -> ExecutionModel:
    spec = make_spec(**spec_overrides)
    return ExecutionModel(spec, ExecutionConfig())


def test_intraday_trade_does_not_pay_swap() -> None:
    model = _model(swap_long=Decimal("5"), swap_short=Decimal("5"))
    entry = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    exit_ = datetime(2026, 6, 1, 18, 0, tzinfo=UTC)
    assert count_swap_rollovers(entry, exit_, 21) == 0
    assert model.swap_cost(_trade(entry_time=entry), exit_) == ZERO


def test_multi_day_trade_pays_one_swap_per_rollover() -> None:
    model = _model(swap_long=Decimal("5"), swap_short=Decimal("5"))
    entry = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    exit_ = datetime(2026, 6, 3, 10, 0, tzinfo=UTC)
    assert count_swap_rollovers(entry, exit_, 21) == 2
    assert model.swap_cost(_trade(entry_time=entry), exit_) == Decimal("1.0")


def test_long_and_short_use_their_own_swap_and_sign() -> None:
    model = _model(swap_long=Decimal("2"), swap_short=Decimal("-3"))
    entry = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    exit_ = datetime(2026, 6, 2, 10, 0, tzinfo=UTC)
    long_cost = model.swap_cost(_trade(side=Side.LONG, entry_time=entry), exit_)
    short_cost = model.swap_cost(_trade(side=Side.SHORT, entry_time=entry), exit_)
    assert long_cost == Decimal("0.2")
    assert short_cost == Decimal("-0.3")


def test_annualized_funding_is_pro_rata_to_holding_period() -> None:
    model = _model(funding_rate_annual=Decimal("0.10"))
    entry = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    exit_ = datetime(2026, 6, 3, 10, 0, tzinfo=UTC)
    cost = model.swap_cost(_trade(entry_time=entry), exit_)
    notional = Decimal("1.1000") * Decimal("0.1") * Decimal("100000")
    expected = notional * Decimal("0.10") * Decimal("2") / Decimal("365")
    assert cost == expected


def test_swap_can_be_disabled_by_config() -> None:
    spec = make_spec(swap_long=Decimal("5"))
    entry = datetime(2026, 6, 1, 10, 0, tzinfo=UTC)
    exit_ = datetime(2026, 6, 3, 10, 0, tzinfo=UTC)
    disabled = ExecutionModel(
        spec, ExecutionConfig(swap_enabled=False, swap_rollover_hour_utc=21)
    )
    assert disabled.swap_cost(_trade(entry_time=entry), exit_) == ZERO


def _multi_day_dataset() -> MarketDataset:
    base = signal_dataset(
        m5_rows=[("1.1070", "1.1075", "1.1065", "1.1070")],
        spec=make_spec(swap_long=Decimal("5")),
    )
    item = base.symbols[0]
    extra = Candle(
        symbol=item.symbol,
        venue=item.venue,
        timeframe=Timeframe.M5,
        open_time=datetime(2026, 6, 3, 11, 30, tzinfo=UTC),
        open=Decimal("1.1070"),
        high=Decimal("1.1075"),
        low=Decimal("1.1065"),
        close=Decimal("1.1070"),
        volume=1.0,
        is_closed=True,
    )
    new_item = SymbolData(
        symbol=item.symbol,
        venue=item.venue,
        spec=item.spec,
        h4=item.h4,
        m15=item.m15,
        m5=item.m5 + (extra,),
        spread=item.spread,
        commission_per_lot=item.commission_per_lot,
    )
    return MarketDataset((new_item,), dataset_ref="swap-multi-day")


def test_backtest_charges_swap_on_a_multi_day_hold() -> None:
    result = run_backtest(_multi_day_dataset(), signal_config())
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.exit_reason == "END_OF_DATA"
    assert count_swap_rollovers(
        trade.entry_time, trade.exit_time, 21
    ) == 2
    assert trade.swap_cost == Decimal("0.6")
    assert trade.net_pnl == Decimal("-0.6")
    assert trade.net_pnl_before_swap == ZERO


def test_backtest_charges_no_swap_for_a_same_day_close() -> None:
    result = run_backtest(
        signal_dataset(
            m5_rows=WIN_ROWS, spec=make_spec(swap_long=Decimal("5"))
        ),
        signal_config(),
    )
    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.swap_cost == ZERO
    assert trade.net_pnl == Decimal("120.000")
