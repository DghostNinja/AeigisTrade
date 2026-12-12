"""Hand-built fixtures for the Phase 5 backtest tests."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Sequence

from aeigis.backtest import MarketDataset, SymbolData
from aeigis.backtest.models import ClosedTrade
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.contracts.market import Candle
from tests.unit.risk_fixtures import make_spec
from tests.unit.smc_fixtures import (
    H4_BULLISH,
    H4_START,
    M15_BOS,
    M15_START,
    M5_CONFIRM,
    M5_START,
    SYMBOL,
    VENUE,
    cfg,
    make_series,
)

UTC = timezone.utc
Row = tuple[str, str, str, str]
# M5_CONFIRM ends with a candle closing at 11:35 (the first confirmation bar).
ENTRY_CLOSE = datetime(2026, 6, 1, 11, 35, tzinfo=UTC)
NEXT_OPEN = datetime(2026, 6, 1, 11, 35, tzinfo=UTC)  # opens at 11:35, closes 11:40

WIN_ROWS: list[Row] = [("1.1070", "1.2000", "1.1065", "1.1500")]
LOSS_ROWS: list[Row] = [("1.1070", "1.1080", "1.0900", "1.0950")]
GAP_ROWS: list[Row] = [("1.0900", "1.0950", "1.0880", "1.0920")]
OPEN_ROWS: list[Row] = [
    ("1.1070", "1.1085", "1.1065", "1.1080"),
    ("1.1080", "1.1090", "1.1075", "1.1085"),
    ("1.1085", "1.1095", "1.1080", "1.1090"),
    ("1.1090", "1.1100", "1.1085", "1.1095"),
    ("1.1095", "1.1120", "1.1090", "1.1110"),
    ("1.1110", "1.1125", "1.1105", "1.1120"),
]


def m5_with(symbol: str, rows: Sequence[Row]) -> tuple[Candle, ...]:
    base = make_series(
        Timeframe.M5, M5_CONFIRM, M5_START, symbol=symbol
    )
    start = M5_START + Timeframe.M5.duration * len(M5_CONFIRM)
    extra = make_series(Timeframe.M5, rows, start, symbol=symbol)
    return tuple(base + extra)


def signal_dataset(
    *,
    symbol: str = SYMBOL,
    venue: Venue = VENUE,
    m5_rows: Sequence[Row] = WIN_ROWS,
    spec=None,
    spread=None,
    commission_per_lot=None,
) -> MarketDataset:
    h4 = make_series(Timeframe.H4, H4_BULLISH, H4_START, symbol=symbol)
    m15 = make_series(Timeframe.M15, M15_BOS, M15_START, symbol=symbol)
    m5 = m5_with(symbol, m5_rows)
    item = SymbolData(
        symbol=symbol,
        venue=venue,
        spec=spec or make_spec(symbol=symbol),
        h4=tuple(h4),
        m15=tuple(m15),
        m5=m5,
        spread=spread,
        commission_per_lot=commission_per_lot,
    )
    return MarketDataset((item,), dataset_ref=f"test:{symbol}")


def multi_signal_dataset(symbols: Sequence[str]) -> MarketDataset:
    items = []
    for symbol in symbols:
        h4 = make_series(Timeframe.H4, H4_BULLISH, H4_START, symbol=symbol)
        m15 = make_series(Timeframe.M15, M15_BOS, M15_START, symbol=symbol)
        m5 = m5_with(symbol, WIN_ROWS)
        items.append(
            SymbolData(
                symbol=symbol,
                venue=VENUE,
                spec=make_spec(symbol=symbol),
                h4=tuple(h4),
                m15=tuple(m15),
                m5=m5,
            )
        )
    return MarketDataset(tuple(items), dataset_ref="multi")


def bare_m5_dataset(count: int, symbol: str = SYMBOL, start: datetime | None = None) -> MarketDataset:
    start = start or datetime(2026, 1, 1, tzinfo=UTC)
    candles = []
    for i in range(count):
        candles.append(
            Candle(
                symbol=symbol,
                venue=VENUE,
                timeframe=Timeframe.M5,
                open_time=start + Timeframe.M5.duration * i,
                open=Decimal("1.1000"),
                high=Decimal("1.1010"),
                low=Decimal("1.0990"),
                close=Decimal("1.1005"),
                volume=1.0,
                is_closed=True,
            )
        )
    item = SymbolData(
        symbol=symbol,
        venue=VENUE,
        spec=make_spec(symbol=symbol),
        h4=(),
        m15=(),
        m5=tuple(candles),
    )
    return MarketDataset((item,), dataset_ref="bare")


def make_closed_trade(
    *,
    symbol: str = "EUR/USD",
    side: Side = Side.LONG,
    timeframe: Timeframe = Timeframe.M15,
    net_pnl: str = "100",
    risk_amount: str = "50",
    equity_at_entry: str = "1000",
    entry_time: datetime | None = None,
    exit_time: datetime | None = None,
    session: str = "LONDON",
    regime: str = "TREND_UP",
    entry_commission: str = "0",
    exit_commission: str = "0",
    spread_slippage_cost: str = "0",
    exit_reason: str = "TP",
) -> ClosedTrade:
    entry_time = entry_time or ENTRY_CLOSE
    exit_time = exit_time or entry_time + Timeframe.M5.duration
    net = Decimal(net_pnl)
    risk = Decimal(risk_amount)
    return ClosedTrade(
        trade_id=f"T-{symbol}-{entry_time.isoformat()}-{net_pnl}",
        proposal_id=f"P-{symbol}-{entry_time.isoformat()}-{net_pnl}",
        setup_id=f"S-{symbol}-{entry_time.isoformat()}",
        symbol=symbol,
        venue=VENUE,
        side=side,
        setup_timeframe=timeframe,
        volume=Decimal("0.1"),
        entry_price=Decimal("1.1000"),
        raw_entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
        entry_time=entry_time,
        exit_time=exit_time,
        exit_price=Decimal("1.1100"),
        raw_exit_price=Decimal("1.1100"),
        exit_reason=exit_reason,
        gap_fill=False,
        entry_commission=Decimal(entry_commission),
        exit_commission=Decimal(exit_commission),
        gross_pnl=net,
        net_pnl=net,
        risk_amount=risk,
        r_multiple=float(net / risk),
        equity_at_entry=Decimal(equity_at_entry),
        session=session,
        regime=regime,
        spread=Decimal("0"),
        slippage=Decimal("0"),
        spread_slippage_cost=Decimal(spread_slippage_cost),
    )


def signal_config(**overrides):
    from decimal import Decimal

    from aeigis.backtest import BacktestConfig, ExecutionConfig
    from aeigis.risk.config import RiskConfig

    values = {
        "smc": cfg(),
        "risk": RiskConfig(risk_per_trade_pct=Decimal("0.5")),
        "execution": ExecutionConfig(reward_multiple=Decimal("2.5")),
    }
    values.update(overrides)
    return BacktestConfig(**values)
