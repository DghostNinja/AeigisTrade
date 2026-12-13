"""Realistic fill simulation for the Phase 5 backtester.

Model
-----
* Candles are treated as **mid** prices.
* Every market/stop/limit fill is adjusted adversarially by half the spread plus
  one slippage unit. A long pays more on entry and receives less on exit; a
  short receives less on entry and pays more on exit. Round-trip price cost is
  therefore ``spread + 2 * slippage`` - exactly the model used by the risk
  engine when it validates R:R and sizes the position.
* Commission is charged per lot on both entry and exit.
* Stops and targets are triggered by the raw candle high/low. A gap through the
  stop fills at the (worse) candle open. A favorable gap through the target
  receives no gap credit (fills at the target), which keeps results conservative.
* If both stop and target are touched in one bar the configured tie-break
  decides; the default is ``SL_FIRST`` (worst case).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_DOWN
from typing import Optional

from aeigis.backtest.config import ExecutionConfig, TieBreak
from aeigis.backtest.models import Fill, OpenTrade
from aeigis.contracts.enums import Side
from aeigis.contracts.market import Candle, SymbolSpec
from aeigis.contracts.timestamps import ensure_utc

ZERO = Decimal("0")
ONE = Decimal("1")
DAYS_PER_YEAR = Decimal("365")
SECONDS_PER_DAY = Decimal("86400")
VOLUME_QUANTUM = Decimal("0.00000001")


def price_value_per_lot(spec: SymbolSpec) -> Decimal:
    """Money (account currency) gained per 1.0 price unit per lot."""
    if spec.tick_size > ZERO and spec.tick_value > ZERO:
        return spec.tick_value / spec.tick_size
    return spec.contract_size


def count_swap_rollovers(
    entry_time: datetime, exit_time: datetime, rollover_hour_utc: int
) -> int:
    """Number of daily swap/session boundaries crossed while a trade is open.

    A trade opened and closed on the same side of a boundary incurs no swap.
    A multi-day hold is charged once per boundary crossed, including a close
    exactly at the boundary.
    """
    entry = ensure_utc(entry_time)
    exit_ = ensure_utc(exit_time)
    if exit_ <= entry:
        return 0
    boundary = datetime.combine(
        entry.date(), time(hour=rollover_hour_utc), tzinfo=timezone.utc
    )
    if boundary <= entry:
        boundary += timedelta(days=1)
    if boundary > exit_:
        return 0
    return int((exit_ - boundary) // timedelta(days=1)) + 1


def floor_volume(value: Decimal, step: Optional[Decimal]) -> Decimal:
    if step is not None and step > ZERO:
        return (value / step).to_integral_value(rounding=ROUND_DOWN) * step
    return value.quantize(VOLUME_QUANTUM, rounding=ROUND_DOWN)


@dataclass(frozen=True)
class ExitResolution:
    time: datetime
    price: Decimal
    raw_price: Decimal
    reason: str
    gap_fill: bool


class ExecutionModel:
    """Per-symbol deterministic execution calculator."""

    def __init__(
        self,
        spec: SymbolSpec,
        config: ExecutionConfig,
        *,
        spread: Optional[Decimal] = None,
        commission_per_lot: Optional[Decimal] = None,
    ) -> None:
        override_spread = config.spread_overrides.get(spec.symbol)
        override_commission = config.commission_overrides.get(spec.symbol)
        resolved_spread = (
            override_spread
            if override_spread is not None
            else (
                spread
                if spread is not None
                else (spec.spread_typical if spec.spread_typical is not None else ZERO)
            )
        )
        resolved_commission = (
            override_commission
            if override_commission is not None
            else (
                commission_per_lot
                if commission_per_lot is not None
                else (
                    spec.commission_per_lot
                    if spec.commission_per_lot is not None
                    else ZERO
                )
            )
        )
        override_swap_long = config.swap_long_overrides.get(spec.symbol)
        override_swap_short = config.swap_short_overrides.get(spec.symbol)
        override_funding = config.funding_rate_annual_overrides.get(spec.symbol)
        self.spec = spec
        self.config = config
        self.spread = Decimal(str(resolved_spread))
        self.commission_per_lot = Decimal(str(resolved_commission))
        self.slippage = config.slippage_per_side
        self.half_spread = self.spread / Decimal("2")
        self.price_value = price_value_per_lot(spec)
        self.volume_step = spec.volume_step
        self.min_volume = spec.min_volume
        self.swap_enabled = config.swap_enabled
        self.swap_rollover_hour_utc = config.swap_rollover_hour_utc
        self.swap_long = Decimal(
            str(override_swap_long)
            if override_swap_long is not None
            else (spec.swap_long if spec.swap_long is not None else ZERO)
        )
        self.swap_short = Decimal(
            str(override_swap_short)
            if override_swap_short is not None
            else (spec.swap_short if spec.swap_short is not None else ZERO)
        )
        self.funding_rate_annual = Decimal(
            str(override_funding)
            if override_funding is not None
            else (
                spec.funding_rate_annual
                if spec.funding_rate_annual is not None
                else ZERO
            )
        )

    # -- volume ---------------------------------------------------------
    def executable_volume(self, approved_volume: Decimal) -> Decimal:
        fraction = self.config.partial_fill_fraction
        requested = (
            approved_volume
            if fraction is None
            else approved_volume * fraction
        )
        filled = floor_volume(requested, self.volume_step)
        if filled <= ZERO:
            return ZERO
        if self.min_volume is not None and filled < self.min_volume:
            return ZERO
        return filled

    # -- entry ----------------------------------------------------------
    def entry_fill(
        self, reference_price: Decimal, side: Side, volume: Decimal, time: datetime
    ) -> Fill:
        adverse = self.half_spread + self.slippage
        price = (
            reference_price + adverse
            if side is Side.LONG
            else reference_price - adverse
        )
        return Fill(
            time=time,
            price=price,
            volume=volume,
            commission=self.commission_per_lot * volume,
            slippage=self.slippage,
            spread=self.spread,
        )

    # -- exits ----------------------------------------------------------
    def resolve_exit(
        self, trade: OpenTrade, candle: Candle
    ) -> Optional[ExitResolution]:
        if trade.side is Side.LONG:
            sl_hit = candle.low <= trade.stop_loss
            tp_hit = candle.high >= trade.take_profit
        else:
            sl_hit = candle.high >= trade.stop_loss
            tp_hit = candle.low <= trade.take_profit

        if not sl_hit and not tp_hit:
            self._maybe_arm_breakeven(trade, candle)
            return None

        if sl_hit and tp_hit:
            reason = (
                "SL"
                if self.config.tie_break is TieBreak.SL_FIRST
                else "TP"
            )
            if reason == "SL":
                return self._stop_exit(trade, candle)
            return self._target_exit(
                trade, candle, gap_fill=self._target_gapped(trade, candle)
            )
        if sl_hit:
            return self._stop_exit(trade, candle)
        return self._target_exit(
            trade, candle, gap_fill=self._target_gapped(trade, candle)
        )

    def _maybe_arm_breakeven(self, trade: OpenTrade, candle: Candle) -> None:
        """Move the stop to entry once price has moved ``breakeven_at_r`` in favour.

        The check runs only after a candle closes without touching the stop or
        target, so a same-bar spike and reversal is never credited. The move is
        one-shot and only ever tightens the stop.
        """
        trigger_r = self.config.breakeven_at_r
        if trigger_r is None or trade.breakeven_armed:
            return
        initial_stop = (
            trade.initial_stop_loss
            if trade.initial_stop_loss is not None
            else trade.stop_loss
        )
        if trade.side is Side.LONG:
            risk = trade.entry_price - initial_stop
            if risk <= ZERO:
                return
            if candle.high < trade.entry_price + trigger_r * risk:
                return
            if trade.entry_price > trade.stop_loss:
                trade.stop_loss = trade.entry_price
            trade.breakeven_armed = True
            return

        risk = initial_stop - trade.entry_price
        if risk <= ZERO:
            return
        if candle.low > trade.entry_price - trigger_r * risk:
            return
        if trade.entry_price < trade.stop_loss:
            trade.stop_loss = trade.entry_price
        trade.breakeven_armed = True

    @staticmethod
    def _target_gapped(trade: OpenTrade, candle: Candle) -> bool:
        if trade.side is Side.LONG:
            return candle.open >= trade.take_profit
        return candle.open <= trade.take_profit

    def _stop_exit(
        self, trade: OpenTrade, candle: Candle
    ) -> ExitResolution:
        if trade.side is Side.LONG:
            gapped = candle.open <= trade.stop_loss
            raw_price = min(candle.open, trade.stop_loss) if gapped else trade.stop_loss
            price = raw_price - self.half_spread - self.slippage
        else:
            gapped = candle.open >= trade.stop_loss
            raw_price = max(candle.open, trade.stop_loss) if gapped else trade.stop_loss
            price = raw_price + self.half_spread + self.slippage
        return ExitResolution(
            time=candle.close_time,
            price=price,
            raw_price=raw_price,
            reason="SL",
            gap_fill=gapped,
        )

    def _target_exit(
        self, trade: OpenTrade, candle: Candle, *, gap_fill: bool
    ) -> ExitResolution:
        raw_price = trade.take_profit
        if trade.side is Side.LONG:
            price = raw_price - self.half_spread - self.slippage
        else:
            price = raw_price + self.half_spread + self.slippage
        return ExitResolution(
            time=candle.close_time,
            price=price,
            raw_price=raw_price,
            reason="TP",
            gap_fill=gap_fill,
        )

    def forced_exit(
        self, trade: OpenTrade, *, raw_price: Decimal, time: datetime
    ) -> ExitResolution:
        """Liquidate an open trade at the end of the data period."""
        if trade.side is Side.LONG:
            price = raw_price - self.half_spread - self.slippage
        else:
            price = raw_price + self.half_spread + self.slippage
        return ExitResolution(
            time=time,
            price=price,
            raw_price=raw_price,
            reason="END_OF_DATA",
            gap_fill=False,
        )

    # -- P&L ------------------------------------------------------------
    def gross_pnl(self, trade: OpenTrade, exit_price: Decimal) -> Decimal:
        direction = Decimal("1") if trade.side is Side.LONG else Decimal("-1")
        return (
            (exit_price - trade.entry_price)
            * direction
            * trade.volume
            * self.price_value
        )

    def spread_slippage_cost(self, trade: OpenTrade, exit_price: Decimal) -> Decimal:
        """Round-trip price cost implied by the adversarial fill adjustment."""
        cost_per_unit = self.spread + self.slippage * Decimal("2")
        return cost_per_unit * trade.volume * self.price_value

    def swap_cost(self, trade: OpenTrade, exit_time: datetime) -> Decimal:
        """Deterministic swap/funding cost accrued over the holding period.

        Per-lot/day swaps are charged once per daily rollover boundary crossed.
        An annualized funding rate is applied pro rata to the exact holding
        period on notional, with longs paying positive funding and shorts
        receiving it. Unconfigured instruments return zero: costs are never
        invented. A negative result is a credit, not a cost.
        """
        if not self.swap_enabled:
            return ZERO
        entry = ensure_utc(trade.entry_time)
        exit_ = ensure_utc(exit_time)
        if exit_ <= entry:
            return ZERO

        nights = count_swap_rollovers(
            entry, exit_, self.swap_rollover_hour_utc
        )
        per_day = (
            self.swap_long if trade.side is Side.LONG else self.swap_short
        )
        fixed_swap = per_day * trade.volume * Decimal(nights)

        funding = ZERO
        if self.funding_rate_annual != ZERO:
            holding_days = Decimal(
                str((exit_ - entry).total_seconds())
            ) / SECONDS_PER_DAY
            notional = (
                trade.entry_price * trade.volume * self.spec.contract_size
            )
            direction = ONE if trade.side is Side.LONG else -ONE
            funding = (
                notional
                * self.funding_rate_annual
                * holding_days
                / DAYS_PER_YEAR
                * direction
            )
        return fixed_swap + funding
