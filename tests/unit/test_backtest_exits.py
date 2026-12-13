from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from aeigis.backtest import ExecutionConfig, ExecutionModel, OpenTrade, run_backtest
from aeigis.backtest.config import BacktestConfig, StopMode
from aeigis.backtest.proposals import build_proposal, resolve_stop_price
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle
from aeigis.smc import analyze
from aeigis.smc.enums import Bias, Direction, OBStatus, SwingKind
from aeigis.smc.models import SetupCandidate, SwingPoint
from aeigis.smc.utils import closed_candles
from tests.unit.backtest_fixtures import WIN_ROWS, signal_config, signal_dataset
from tests.unit.risk_fixtures import make_spec
from tests.unit.smc_fixtures import (
    AS_OF,
    SYMBOL,
    VENUE,
    bullish_h4,
    cfg,
    m15_bos,
    m5_confirm,
)

UTC = timezone.utc
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)


def _swing(
    *, index: int, price: str, moment: datetime, kind: SwingKind
) -> SwingPoint:
    return SwingPoint(
        symbol=SYMBOL,
        timeframe=Timeframe.M15,
        index=index,
        price=Decimal(price),
        time=moment,
        kind=kind,
        strength=0.001,
        confirm_index=index + 1,
        confirmed_time=moment + Timeframe.M15.duration,
    )


def _setup(
    *, direction: Direction = Direction.BULLISH, ob_low: str = "1.1000",
    ob_high: str = "1.1050",
) -> SetupCandidate:
    return SetupCandidate(
        setup_id="SETUP-TEST",
        symbol=SYMBOL,
        timeframe=Timeframe.M15,
        direction=direction,
        bias=Bias.BULLISH,
        bos_event_id="EVENT",
        bos_break_time=NOW,
        bos_break_close=Decimal("1.1050"),
        bos_reference_price=Decimal("1.1040"),
        ob_id="OB-TEST",
        ob_low=Decimal(ob_low),
        ob_high=Decimal(ob_high),
        ob_status=OBStatus.FRESH,
        ob_formed_time=NOW,
        displacement_time=NOW,
        fvg_refs=(),
        liquidity_notes=(),
        reasons=(),
        created_at=NOW,
        valid_until=NOW + timedelta(hours=4),
        valid=True,
    )


def _flat_m5(price: str = "1.1000", count: int = 3) -> tuple[Candle, ...]:
    level = Decimal(price)
    return tuple(
        Candle(
            symbol=SYMBOL,
            venue=VENUE,
            timeframe=Timeframe.M5,
            open_time=NOW + Timeframe.M5.duration * index,
            open=level,
            high=level + Decimal("0.0002"),
            low=level - Decimal("0.0002"),
            close=level,
            volume=1.0,
            is_closed=True,
        )
        for index in range(count)
    )


def test_structure_stop_sits_beyond_the_anchoring_swing() -> None:
    setup = _setup()
    older = _swing(
        index=0,
        price="1.0900",
        moment=NOW - timedelta(hours=2),
        kind=SwingKind.LOW,
    )
    anchor = _swing(
        index=1,
        price="1.0950",
        moment=NOW - timedelta(minutes=15),
        kind=SwingKind.LOW,
    )
    swings = (older, anchor)

    ob_edge = resolve_stop_price(
        setup,
        swings,
        ExecutionConfig(stop_mode=StopMode.OB_EDGE),
        _flat_m5(),
    )
    structure = resolve_stop_price(
        setup,
        swings,
        ExecutionConfig(
            stop_mode=StopMode.STRUCTURE,
            structure_stop_atr_multiple=Decimal("0"),
        ),
        _flat_m5(),
    )
    assert ob_edge == Decimal("1.1000")
    assert structure == Decimal("1.0950")
    assert structure < ob_edge


def test_structure_stop_adds_the_atr_buffer() -> None:
    setup = _setup()
    swings = (
        _swing(
            index=1,
            price="1.0950",
            moment=NOW - timedelta(minutes=15),
            kind=SwingKind.LOW,
        ),
    )
    atr = Decimal("0.0004")
    stop = resolve_stop_price(
        setup,
        swings,
        ExecutionConfig(
            stop_mode=StopMode.STRUCTURE,
            structure_stop_atr_multiple=Decimal("0.5"),
        ),
        _flat_m5(),
    )
    assert stop == Decimal("1.0950") - Decimal("0.5") * atr


def test_structure_stop_for_short_uses_the_prior_swing_high() -> None:
    setup = _setup(direction=Direction.BEARISH, ob_low="1.0950", ob_high="1.1000")
    swings = (
        _swing(
            index=1,
            price="1.1050",
            moment=NOW - timedelta(minutes=15),
            kind=SwingKind.HIGH,
        ),
    )
    stop = resolve_stop_price(
        setup,
        swings,
        ExecutionConfig(
            stop_mode=StopMode.STRUCTURE,
            structure_stop_atr_multiple=Decimal("0"),
        ),
        _flat_m5(),
    )
    assert stop == Decimal("1.1050")


def test_build_proposal_uses_structure_stop_when_configured() -> None:
    bundle = analyze(
        SYMBOL,
        bullish_h4(),
        m15_bos(),
        m5_confirm(),
        cfg(),
        as_of=AS_OF,
    )
    closed_m5 = closed_candles(m5_confirm(), AS_OF)
    ob_edge = build_proposal(
        bundle,
        closed_m5,
        signal_config(
            execution=ExecutionConfig(
                reward_multiple=Decimal("2.5"),
                stop_mode=StopMode.OB_EDGE,
            )
        ),
        venue=VENUE,
    )
    structure = build_proposal(
        bundle,
        closed_m5,
        signal_config(
            execution=ExecutionConfig(
                reward_multiple=Decimal("2.5"),
                stop_mode=StopMode.STRUCTURE,
            )
        ),
        venue=VENUE,
    )
    assert ob_edge is not None and structure is not None
    assert ob_edge.stop_loss == Decimal("1.0990")
    assert structure.stop_loss < ob_edge.stop_loss


def _breakeven_model() -> ExecutionModel:
    return ExecutionModel(
        make_spec(),
        ExecutionConfig(breakeven_at_r=Decimal("1")),
    )


def _open_long(model: ExecutionModel) -> OpenTrade:
    fill = model.entry_fill(Decimal("1.1000"), Side.LONG, Decimal("1"), NOW)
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
        initial_stop_loss=Decimal("1.0950"),
    )


def _m5(high: str, low: str, close: str) -> Candle:
    return Candle(
        symbol=SYMBOL,
        venue=Venue.OANDA,
        timeframe=Timeframe.M5,
        open_time=NOW + Timeframe.M5.duration,
        open=Decimal("1.1000"),
        high=Decimal(high),
        low=Decimal(low),
        close=Decimal(close),
        volume=1.0,
        is_closed=True,
    )


def test_breakeven_moves_stop_to_entry_after_one_r() -> None:
    model = _breakeven_model()
    trade = _open_long(model)

    below_trigger = model.resolve_exit(trade, _m5("1.1040", "1.0990", "1.1030"))
    assert below_trigger is None
    assert trade.stop_loss == Decimal("1.0950")

    assert model.resolve_exit(trade, _m5("1.1060", "1.0990", "1.1040")) is None
    assert trade.stop_loss == trade.entry_price
    assert trade.breakeven_armed is True

    resolution = model.resolve_exit(trade, _m5("1.1010", "1.0995", "1.0998"))
    assert resolution is not None
    assert resolution.reason == "SL"
    assert resolution.raw_price == trade.entry_price


def test_breakeven_is_disabled_by_default() -> None:
    model = ExecutionModel(make_spec(), ExecutionConfig())
    trade = _open_long(model)
    assert model.resolve_exit(trade, _m5("1.1060", "1.0990", "1.1040")) is None
    assert trade.stop_loss == Decimal("1.0950")
    assert trade.breakeven_armed is False


@pytest.mark.parametrize("multiple", ["1.5", "2.0", "3.0"])
def test_target_multiple_is_configurable(multiple: str) -> None:
    from aeigis.risk.config import RiskConfig

    reward = Decimal(multiple)
    config = signal_config(
        risk=RiskConfig(
            risk_per_trade_pct=Decimal("0.5"), min_rr=Decimal("1.0")
        ),
        execution=ExecutionConfig(reward_multiple=reward),
    )
    result = run_backtest(signal_dataset(m5_rows=WIN_ROWS), config)
    assert len(result.trades) == 1
    trade = result.trades[0]
    risk = trade.entry_price - trade.stop_loss
    assert trade.exit_reason == "TP"
    assert trade.take_profit == trade.entry_price + reward * risk
    assert trade.r_multiple == pytest.approx(float(reward))


def test_structure_stop_with_breakeven_is_deterministic() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    config = BacktestConfig.tradeable()
    first = run_backtest(dataset, config)
    second = run_backtest(dataset, config)
    assert first.trades == second.trades
    assert first.equity_curve == second.equity_curve
    assert first.config_hash == second.config_hash
