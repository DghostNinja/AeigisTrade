from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from statistics import fmean, stdev

from aeigis.backtest import (
    EquityPoint,
    MarketDataset,
    SymbolData,
    compute_baseline,
    compute_breakdowns,
    compute_metrics,
)
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle
from tests.unit.backtest_fixtures import ENTRY_CLOSE, make_closed_trade
from tests.unit.risk_fixtures import make_spec

UTC = timezone.utc


def trades_sequence():
    nets = ["100", "200", "-50", "-100"]
    result = []
    for index, net in enumerate(nets):
        moment = ENTRY_CLOSE + timedelta(minutes=5 * index)
        result.append(
            make_closed_trade(
                net_pnl=net,
                risk_amount="50",
                equity_at_entry="1000",
                entry_time=moment,
                exit_time=moment + timedelta(minutes=5),
                entry_commission="1",
                exit_commission="1",
                spread_slippage_cost="2",
            )
        )
    return result


def test_core_metrics_match_hand_calculation() -> None:
    stats = compute_metrics(trades_sequence(), initial_balance=Decimal("1000"))
    assert stats.total_trades == 4
    assert (stats.wins, stats.losses, stats.breakeven) == (2, 2, 0)
    assert stats.win_rate == 0.5
    assert stats.profit_factor == 2.0
    assert stats.net_pnl == Decimal("150")
    assert stats.gross_profit == Decimal("300")
    assert stats.gross_loss == Decimal("150")
    assert stats.avg_win == Decimal("150")
    assert stats.avg_loss == Decimal("-75")
    assert stats.expectancy == Decimal("37.5")
    assert stats.avg_r == 0.75
    assert stats.max_consecutive_wins == 2
    assert stats.max_consecutive_losses == 2
    assert stats.max_drawdown == Decimal("150")
    assert stats.max_drawdown_pct == float(Decimal("150") / Decimal("1300") * 100)
    assert stats.recovery_factor == 1.0
    assert stats.net_return_pct == 15.0


def test_cost_aggregates_match_hand_calculation() -> None:
    stats = compute_metrics(trades_sequence(), initial_balance=Decimal("1000"))
    assert stats.commission_costs == Decimal("8")
    assert stats.spread_slippage_costs == Decimal("8")
    assert stats.total_costs == Decimal("16")


def test_sharpe_and_sortino_use_per_trade_returns() -> None:
    stats = compute_metrics(trades_sequence(), initial_balance=Decimal("1000"))
    returns = [0.1, 0.2, -0.05, -0.1]
    mean = fmean(returns)
    expected_sharpe = mean / stdev(returns)
    downside = fmean([min(r, 0.0) ** 2 for r in returns]) ** 0.5
    assert stats.sharpe == expected_sharpe
    assert stats.sortino == mean / downside


def test_drawdown_from_equity_curve() -> None:
    curve = tuple(
        EquityPoint(
            time=ENTRY_CLOSE + timedelta(minutes=5 * i),
            balance=Decimal("1000"),
            equity=Decimal(value),
            open_positions=0,
            realized_pnl=Decimal("0"),
            drawdown_pct=0.0,
        )
        for i, value in enumerate(("1000", "1100", "900", "950"))
    )
    stats = compute_metrics(
        [], initial_balance=Decimal("1000"), equity_curve=curve
    )
    assert stats.max_drawdown == Decimal("200")
    assert stats.max_drawdown_pct == float(Decimal("200") / Decimal("1100") * 100)
    assert stats.net_return_pct == -5.0


def test_no_trades_has_undefined_ratios() -> None:
    stats = compute_metrics([], initial_balance=Decimal("1000"))
    assert stats.total_trades == 0
    assert stats.win_rate is None
    assert stats.profit_factor is None
    assert stats.expectancy is None
    assert stats.recovery_factor is None
    assert stats.sharpe is None
    assert stats.sortino is None


def test_profit_factor_is_none_when_there_are_no_losses() -> None:
    stats = compute_metrics(
        [make_closed_trade(net_pnl="100")], initial_balance=Decimal("1000")
    )
    assert stats.profit_factor is None


def test_breakdowns_group_by_symbol_timeframe_session_regime_and_side() -> None:
    specs = [
        ("EUR/USD", Side.LONG, Timeframe.M15, "LONDON", "TREND_UP", "100"),
        ("EUR/USD", Side.SHORT, Timeframe.M5, "ASIA", "RANGING", "-50"),
        ("GBP/USD", Side.LONG, Timeframe.M15, "LONDON", "TREND_UP", "200"),
        ("GBP/USD", Side.SHORT, Timeframe.M5, "ASIA", "RANGING", "-100"),
    ]
    trades = []
    for index, (symbol, side, tf, session, regime, net) in enumerate(specs):
        moment = ENTRY_CLOSE + timedelta(minutes=5 * index)
        trades.append(
            make_closed_trade(
                symbol=symbol,
                side=side,
                timeframe=tf,
                session=session,
                regime=regime,
                net_pnl=net,
                entry_time=moment,
                exit_time=moment + timedelta(minutes=5),
            )
        )
    breakdowns = compute_breakdowns(trades)
    assert breakdowns["by_symbol"]["EUR/USD"].net_pnl == Decimal("50")
    assert breakdowns["by_symbol"]["GBP/USD"].net_pnl == Decimal("100")
    assert breakdowns["by_timeframe"]["M15"].net_pnl == Decimal("300")
    assert breakdowns["by_timeframe"]["M5"].net_pnl == Decimal("-150")
    assert breakdowns["by_session"]["LONDON"].net_pnl == Decimal("300")
    assert breakdowns["by_session"]["ASIA"].net_pnl == Decimal("-150")
    assert breakdowns["by_regime"]["TREND_UP"].net_pnl == Decimal("300")
    assert breakdowns["by_regime"]["RANGING"].net_pnl == Decimal("-150")
    assert breakdowns["by_side"]["LONG"].net_pnl == Decimal("300")
    assert breakdowns["by_side"]["SHORT"].net_pnl == Decimal("-150")


def _series(symbol: str, closes: list[str]) -> SymbolData:
    start = datetime(2026, 1, 1, tzinfo=UTC)
    candles = tuple(
        Candle(
            symbol=symbol,
            venue=Venue.OANDA,
            timeframe=Timeframe.M5,
            open_time=start + Timeframe.M5.duration * i,
            open=Decimal(close),
            high=Decimal(close),
            low=Decimal(close),
            close=Decimal(close),
            volume=1.0,
            is_closed=True,
        )
        for i, close in enumerate(closes)
    )
    return SymbolData(
        symbol=symbol,
        venue=Venue.OANDA,
        spec=make_spec(symbol=symbol),
        h4=(),
        m15=(),
        m5=candles,
    )


def test_baseline_is_long_only_buy_and_hold() -> None:
    dataset = MarketDataset(
        (_series("A", ["100", "110"]), _series("B", ["200", "180"])),
        dataset_ref="baseline",
    )
    baseline = compute_baseline(dataset)
    assert baseline["per_symbol"]["A"]["return_pct"] == 10.0
    assert baseline["per_symbol"]["B"]["return_pct"] == -10.0
    assert baseline["portfolio_return_pct"] == 0.0
