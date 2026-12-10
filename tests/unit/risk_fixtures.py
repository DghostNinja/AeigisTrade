from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from aeigis.contracts.account import Position
from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.market import SymbolSpec
from aeigis.risk import RiskConfig, RiskRequest, TradeOutcome

UTC = timezone.utc
NOW = datetime(2026, 6, 1, 12, 0, 0, tzinfo=UTC)
VERIFIED = datetime(2026, 5, 1, 0, 0, 0, tzinfo=UTC)


def make_spec(**overrides) -> SymbolSpec:
    values = dict(
        symbol="EUR/USD",
        venue=Venue.OANDA,
        base_asset="EUR",
        quote_asset="USD",
        contract_size=Decimal("100000"),
        tick_size=Decimal("0.0001"),
        tick_value=Decimal("10"),
        currency="USD",
        min_volume=Decimal("0.01"),
        max_volume=Decimal("100"),
        volume_step=Decimal("0.01"),
        leverage=None,
        spread_typical=None,
        commission_per_lot=None,
        is_futures=False,
        specs_verified_at=VERIFIED,
    )
    values.update(overrides)
    return SymbolSpec(**values)


def make_position(
    *,
    symbol: str = "EUR/USD",
    side: Side = Side.LONG,
    volume: str = "0.05",
    entry_price: str = "1.1050",
) -> Position:
    return Position(
        position_id=f"{symbol}-{side.value}-{entry_price}",
        symbol=symbol,
        venue=Venue.OANDA,
        side=side,
        volume=Decimal(volume),
        entry_price=Decimal(entry_price),
        open_time=NOW,
    )


def make_request(**overrides) -> RiskRequest:
    values = dict(
        symbol="EUR/USD",
        venue=Venue.OANDA,
        side=Side.LONG,
        entry_price=Decimal("1.1000"),
        stop_loss=Decimal("1.0950"),
        take_profit=Decimal("1.1100"),
        spec=make_spec(),
        equity=Decimal("10000"),
        balance=Decimal("10000"),
        free_margin=Decimal("10000"),
        open_positions=(),
        realized_pnl_today=Decimal("0"),
        realized_pnl_week=Decimal("0"),
        peak_equity=Decimal("10000"),
        recent_outcomes=(),
        session_time=NOW,
        market_data_time=NOW,
        data_complete=True,
        kill_switch=False,
        spread=Decimal("0"),
        commission_per_lot=Decimal("0"),
        slippage_per_side=Decimal("0"),
    )
    values.update(overrides)
    return RiskRequest(**values)


def make_config(**overrides) -> RiskConfig:
    return RiskConfig(**overrides)


def loss_outcomes(count: int) -> tuple[TradeOutcome, ...]:
    return tuple(TradeOutcome(won=False, pnl=Decimal("-1")) for _ in range(count))


def check(decision, check_id: str):
    matches = [item for item in decision.checks if item.check_id == check_id]
    assert len(matches) == 1, f"expected one {check_id!r} check, got {matches}"
    return matches[0]
