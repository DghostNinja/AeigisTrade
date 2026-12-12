"""Deterministic performance metrics for backtest results.

Money is kept in ``Decimal``. Ratio metrics are plain floats. Sharpe/Sortino are
computed from **per-trade returns** (``net_pnl / equity_at_entry``) and are not
annualised; this is stated explicitly in the generated report and notes.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import Decimal
from statistics import fmean, stdev
from typing import Iterable, Optional, Sequence

from aeigis.backtest.market import MarketDataset
from aeigis.backtest.models import ClosedTrade, EquityPoint

ZERO = Decimal("0")


@dataclass(frozen=True)
class TradeStats:
    total_trades: int
    wins: int
    losses: int
    breakeven: int
    win_rate: Optional[float]
    profit_factor: Optional[float]
    net_pnl: Decimal
    gross_profit: Decimal
    gross_loss: Decimal
    avg_win: Optional[Decimal]
    avg_loss: Optional[Decimal]
    expectancy: Optional[Decimal]
    expectancy_r: Optional[float]
    avg_r: Optional[float]
    max_consecutive_wins: int
    max_consecutive_losses: int
    total_costs: Decimal
    commission_costs: Decimal
    spread_slippage_costs: Decimal
    swap_costs: Decimal
    net_after_swap: Decimal
    net_before_swap: Decimal
    max_drawdown: Decimal
    max_drawdown_pct: float
    recovery_factor: Optional[float]
    sharpe: Optional[float]
    sortino: Optional[float]
    net_return_pct: Optional[float]


def _streaks(trades: Sequence[ClosedTrade]) -> tuple[int, int]:
    best_win = best_loss = 0
    run_win = run_loss = 0
    for trade in trades:
        if trade.net_pnl > ZERO:
            run_win += 1
            run_loss = 0
            best_win = max(best_win, run_win)
        elif trade.net_pnl < ZERO:
            run_loss += 1
            run_win = 0
            best_loss = max(best_loss, run_loss)
        else:
            run_win = run_loss = 0
    return best_win, best_loss


def _drawdown_from_trades(
    trades: Sequence[ClosedTrade], initial_balance: Optional[Decimal]
) -> tuple[Decimal, float]:
    start = initial_balance if initial_balance is not None else ZERO
    equity = start
    peak = start
    max_dd = ZERO
    max_dd_pct = 0.0
    for trade in trades:
        equity += trade.net_pnl
        if equity > peak:
            peak = equity
        if peak > ZERO:
            dd = peak - equity
            if dd > max_dd:
                max_dd = dd
            pct = float(dd / peak * Decimal("100"))
            if pct > max_dd_pct:
                max_dd_pct = pct
    return max_dd, max_dd_pct


def _drawdown_from_curve(
    curve: Sequence[EquityPoint],
) -> tuple[Decimal, float]:
    if not curve:
        return ZERO, 0.0
    peak = curve[0].equity
    max_dd = ZERO
    max_dd_pct = 0.0
    for point in curve:
        if point.equity > peak:
            peak = point.equity
        dd = peak - point.equity
        if dd > max_dd:
            max_dd = dd
        if peak > ZERO:
            pct = float(dd / peak * Decimal("100"))
            if pct > max_dd_pct:
                max_dd_pct = pct
    return max_dd, max_dd_pct


def compute_metrics(
    trades: Sequence[ClosedTrade],
    *,
    initial_balance: Optional[Decimal] = None,
    equity_curve: Optional[Sequence[EquityPoint]] = None,
) -> TradeStats:
    ordered = tuple(sorted(trades, key=lambda t: (t.exit_time, t.trade_id)))
    wins = sum(1 for t in ordered if t.net_pnl > ZERO)
    losses = sum(1 for t in ordered if t.net_pnl < ZERO)
    breakeven = len(ordered) - wins - losses

    net = sum((t.net_pnl for t in ordered), ZERO)
    gross_profit = sum((t.net_pnl for t in ordered if t.net_pnl > ZERO), ZERO)
    gross_loss = -sum((t.net_pnl for t in ordered if t.net_pnl < ZERO), ZERO)
    win_total = sum((t.net_pnl for t in ordered if t.net_pnl > ZERO), ZERO)
    loss_total = sum((t.net_pnl for t in ordered if t.net_pnl < ZERO), ZERO)

    avg_win = win_total / wins if wins else None
    avg_loss = loss_total / losses if losses else None
    expectancy = net / len(ordered) if ordered else None
    r_values = [t.r_multiple for t in ordered if t.r_multiple is not None]
    avg_r = float(fmean(r_values)) if r_values else None

    total_commission = sum(
        (t.entry_commission + t.exit_commission for t in ordered), ZERO
    )
    total_spread_slippage = sum(
        (t.spread_slippage_cost for t in ordered), ZERO
    )
    total_swap = sum((t.swap_cost for t in ordered), ZERO)

    if equity_curve is not None:
        max_dd, max_dd_pct = _drawdown_from_curve(equity_curve)
        start_equity = (
            initial_balance
            if initial_balance is not None
            else equity_curve[0].equity
        )
        end_equity = equity_curve[-1].equity
        net_return = (
            float((end_equity - start_equity) / start_equity * Decimal("100"))
            if start_equity > ZERO
            else None
        )
    else:
        max_dd, max_dd_pct = _drawdown_from_trades(ordered, initial_balance)
        start = initial_balance
        net_return = (
            float(net / start * Decimal("100"))
            if start is not None and start > ZERO
            else None
        )

    recovery = (
        float(net / max_dd) if max_dd > ZERO else None
    )

    returns = [
        float(t.net_pnl / t.equity_at_entry)
        for t in ordered
        if t.equity_at_entry > ZERO
    ]
    if returns:
        mean_return = fmean(returns)
        sharpe = None
        if len(returns) >= 2:
            dispersion = stdev(returns)
            sharpe = mean_return / dispersion if dispersion > 0 else None
        downside = (
            fmean([min(r, 0.0) ** 2 for r in returns]) ** 0.5
        )
        sortino = mean_return / downside if downside > 0 else None
    else:
        sharpe = None
        sortino = None

    best_win, best_loss = _streaks(ordered)
    return TradeStats(
        total_trades=len(ordered),
        wins=wins,
        losses=losses,
        breakeven=breakeven,
        win_rate=(wins / len(ordered)) if ordered else None,
        profit_factor=(
            float(gross_profit / gross_loss) if gross_loss > ZERO else None
        ),
        net_pnl=net,
        gross_profit=gross_profit,
        gross_loss=gross_loss,
        avg_win=avg_win,
        avg_loss=avg_loss,
        expectancy=expectancy,
        expectancy_r=avg_r,
        avg_r=avg_r,
        max_consecutive_wins=best_win,
        max_consecutive_losses=best_loss,
        total_costs=total_commission + total_spread_slippage + total_swap,
        commission_costs=total_commission,
        spread_slippage_costs=total_spread_slippage,
        swap_costs=total_swap,
        net_after_swap=net,
        net_before_swap=net + total_swap,
        max_drawdown=max_dd,
        max_drawdown_pct=max_dd_pct,
        recovery_factor=recovery,
        sharpe=sharpe,
        sortino=sortino,
        net_return_pct=net_return,
    )


def _group(trades: Iterable[ClosedTrade], key) -> dict[str, TradeStats]:
    buckets: dict[str, list[ClosedTrade]] = {}
    for trade in trades:
        buckets.setdefault(str(key(trade)), []).append(trade)
    return {
        name: compute_metrics(bucket)
        for name, bucket in sorted(buckets.items())
    }


def compute_breakdowns(
    trades: Sequence[ClosedTrade],
) -> dict[str, dict[str, TradeStats]]:
    return {
        "by_symbol": _group(trades, lambda t: t.symbol),
        "by_timeframe": _group(trades, lambda t: t.setup_timeframe.value),
        "by_session": _group(trades, lambda t: t.session),
        "by_regime": _group(trades, lambda t: t.regime),
        "by_side": _group(trades, lambda t: t.side.value),
    }


def stats_to_dict(stats: TradeStats) -> dict[str, object]:
    data = asdict(stats)
    for key, value in list(data.items()):
        if isinstance(value, Decimal):
            data[key] = str(value)
    return data


def compute_baseline(dataset: MarketDataset) -> dict[str, object]:
    """Naive long-only buy-and-hold benchmark over each symbol's M5 closes.

    This is intentionally simple and makes no risk-adjustment claims. It exists
    so a strategy's raw return can be read next to the underlying market drift.
    """
    per_symbol: dict[str, dict[str, object]] = {}
    returns: list[float] = []
    for item in dataset.symbols:
        closes = [candle.close for candle in item.m5]
        if len(closes) < 2:
            per_symbol[item.symbol] = {
                "start_close": str(closes[0]) if closes else None,
                "end_close": str(closes[-1]) if closes else None,
                "return_pct": None,
            }
            continue
        start, end = closes[0], closes[-1]
        change = (
            float((end - start) / start * Decimal("100"))
            if start > ZERO
            else None
        )
        if change is not None:
            returns.append(change)
        per_symbol[item.symbol] = {
            "start_close": str(start),
            "end_close": str(end),
            "return_pct": change,
        }
    return {
        "name": "buy_and_hold",
        "per_symbol": per_symbol,
        "portfolio_return_pct": (fmean(returns) if returns else None),
    }
