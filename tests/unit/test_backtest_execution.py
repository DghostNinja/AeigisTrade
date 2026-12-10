from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from aeigis.backtest import ExecutionConfig, ExecutionModel, OpenTrade, TieBreak
from aeigis.backtest.execution import floor_volume, price_value_per_lot
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle
from tests.unit.risk_fixtures import make_spec

UTC = timezone.utc
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
SYMBOL = "EUR/USD"


def candle(
    *,
    open_: str,
    high: str,
    low: str,
    close: str,
    time: datetime = NOW,
) -> Candle:
    return Candle(
        symbol=SYMBOL,
        venue=Venue.OANDA,
        timeframe=Timeframe.M5,
        open_time=time,
        open=Decimal(open_),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=1.0,
        is_closed=True,
    )


def model(**config) -> ExecutionModel:
    return ExecutionModel(make_spec(), ExecutionConfig(**config))


def open_long(model: ExecutionModel, *, volume: str = "1") -> OpenTrade:
    fill = model.entry_fill(
        Decimal("1.1000"), Side.LONG, Decimal(volume), NOW
    )
    return OpenTrade(
        trade_id="T1",
        proposal_id="P1",
        setup_id="S1",
        symbol=SYMBOL,
        venue=Venue.OANDA,
        side=Side.LONG,
        setup_timeframe=Timeframe.M15,
        volume=fill.volume,
        entry_price=fill.price,
        raw_entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
        entry_time=NOW,
        entry_commission=fill.commission,
        risk_amount=Decimal("0"),
        equity_at_entry=Decimal("10000"),
        session="LONDON",
        regime="TREND_UP",
        spread=model.spread,
        slippage=model.slippage,
    )


def open_short(model: ExecutionModel, *, volume: str = "1") -> OpenTrade:
    fill = model.entry_fill(
        Decimal("1.1000"), Side.SHORT, Decimal(volume), NOW
    )
    return OpenTrade(
        trade_id="T2",
        proposal_id="P2",
        setup_id="S2",
        symbol=SYMBOL,
        venue=Venue.OANDA,
        side=Side.SHORT,
        setup_timeframe=Timeframe.M15,
        volume=fill.volume,
        entry_price=fill.price,
        raw_entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.1050"),
        take_profit=Decimal("1.0900"),
        entry_time=NOW,
        entry_commission=fill.commission,
        risk_amount=Decimal("0"),
        equity_at_entry=Decimal("10000"),
        session="LONDON",
        regime="TREND_DOWN",
        spread=model.spread,
        slippage=model.slippage,
    )


def test_entry_fill_applies_half_spread_plus_slippage_and_commission() -> None:
    m = model(
        slippage_per_side=Decimal("0.0001"),
        spread_overrides={SYMBOL: Decimal("0.0002")},
        commission_overrides={SYMBOL: Decimal("5")},
    )
    fill = m.entry_fill(Decimal("1.1000"), Side.LONG, Decimal("1"), NOW)
    assert fill.price == Decimal("1.1002")
    assert fill.commission == Decimal("5")
    assert m.spread == Decimal("0.0002")
    assert m.half_spread == Decimal("0.0001")


def test_price_value_per_lot_uses_tick_ratio() -> None:
    assert price_value_per_lot(make_spec()) == Decimal("100000")


def test_long_take_profit_fill_and_gross_pnl() -> None:
    m = model(
        slippage_per_side=Decimal("0.0001"),
        spread_overrides={SYMBOL: Decimal("0.0002")},
    )
    trade = open_long(m)
    resolution = m.resolve_exit(
        trade,
        candle(open_="1.1000", high="1.1110", low="1.0995", close="1.1100"),
    )
    assert resolution is not None
    assert resolution.reason == "TP"
    assert resolution.raw_price == Decimal("1.1100")
    assert resolution.price == Decimal("1.1098")
    assert m.gross_pnl(trade, resolution.price) == Decimal("960.00")
    assert m.spread_slippage_cost(trade, resolution.price) == Decimal("40.00")


def test_long_stop_loss_fill() -> None:
    m = model()
    trade = open_long(m)
    resolution = m.resolve_exit(
        trade,
        candle(open_="1.0995", high="1.1000", low="1.0940", close="1.0950"),
    )
    assert resolution is not None
    assert resolution.reason == "SL"
    assert resolution.gap_fill is False
    assert resolution.price == Decimal("1.0950")
    assert m.gross_pnl(trade, resolution.price) == Decimal("-500.00")


def test_gap_through_stop_fills_at_worse_open() -> None:
    m = model()
    trade = open_long(m)
    resolution = m.resolve_exit(
        trade,
        candle(open_="1.0900", high="1.0950", low="1.0880", close="1.0920"),
    )
    assert resolution is not None
    assert resolution.reason == "SL"
    assert resolution.gap_fill is True
    assert resolution.raw_price == Decimal("1.0900")
    assert resolution.price == Decimal("1.0900")
    assert m.gross_pnl(trade, resolution.price) == Decimal("-1000.00")


def test_gap_through_target_receives_no_gap_credit() -> None:
    m = model()
    trade = open_long(m)
    resolution = m.resolve_exit(
        trade,
        candle(open_="1.1200", high="1.1250", low="1.1150", close="1.1200"),
    )
    assert resolution is not None
    assert resolution.reason == "TP"
    assert resolution.gap_fill is True
    assert resolution.raw_price == Decimal("1.1100")
    assert resolution.price == Decimal("1.1100")


def test_tie_break_sl_first_is_default_and_tp_first_is_configurable() -> None:
    both = candle(
        open_="1.1000", high="1.1110", low="1.0940", close="1.1000"
    )
    sl_first = model().resolve_exit(open_long(model()), both)
    assert sl_first is not None and sl_first.reason == "SL"
    tp_first_model = model(tie_break=TieBreak.TP_FIRST)
    tp_first = tp_first_model.resolve_exit(open_long(tp_first_model), both)
    assert tp_first is not None and tp_first.reason == "TP"


def test_short_entry_stop_and_target_are_adverse() -> None:
    m = model()
    trade = open_short(m)
    assert trade.entry_price == Decimal("1.1000")
    stop = m.resolve_exit(
        trade,
        candle(open_="1.1040", high="1.1060", low="1.1030", close="1.1050"),
    )
    assert stop is not None and stop.reason == "SL"
    assert stop.price == Decimal("1.1050")
    target = m.resolve_exit(
        trade,
        candle(open_="1.0910", high="1.0920", low="1.0890", close="1.0900"),
    )
    assert target is not None and target.reason == "TP"
    assert target.price == Decimal("1.0900")


def test_partial_fill_fraction_rounds_down_to_volume_step() -> None:
    m = model(partial_fill_fraction=Decimal("0.5"))
    assert m.executable_volume(Decimal("0.08")) == Decimal("0.04")
    assert m.executable_volume(Decimal("0.01")) == Decimal("0.00")


def test_floor_volume_respects_step() -> None:
    assert floor_volume(Decimal("0.089"), Decimal("0.01")) == Decimal("0.08")
    assert floor_volume(Decimal("0.089"), None) == Decimal("0.089")
