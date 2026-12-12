"""TCR backtest: fetch recent Deriv candles, replay TCR, report accuracy.

The runner is intentionally thin. It fetches closed H4/M15/M5 candles through
the same read-only Deriv adapter used by the paper/evidence engines, runs the
production backtester with :meth:`BacktestConfig.tcr`, keeps the trades opened
inside the requested recent window and renders deterministic headline and
per-symbol statistics.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Optional, Sequence

from aeigis.backtest.config import BacktestConfig
from aeigis.backtest.engine import run_backtest
from aeigis.backtest.market import MarketDataset
from aeigis.backtest.metrics import (
    TradeStats,
    compute_breakdowns,
    compute_metrics,
    stats_to_dict,
)
from aeigis.backtest.models import BacktestResult, ClosedTrade
from aeigis.contracts.enums import Venue
from aeigis.forward.live import LiveDataConfig, fetch_dataset

TCR_SYMBOLS: tuple[str, ...] = (
    "frxEURGBP",
    "frxGBPUSD",
    "frxUSDCAD",
    "cryBTCUSD",
    "frxXAUUSD",
)

DEFAULT_DAYS = 21
DEFAULT_PAGE_SIZE = 1400


def fetch_tcr_dataset(
    adapter,
    *,
    symbols: Sequence[str] = TCR_SYMBOLS,
    days: int = DEFAULT_DAYS,
) -> MarketDataset:
    """Fetch enough closed candles for ``days`` plus strategy warmup."""
    days = max(int(days), 1)
    configs = tuple(
        LiveDataConfig(
            symbol=symbol,
            venue=adapter.venue,
            h4_count=max(240, days * 6 + 120),
            m15_count=days * 96 + 400,
            m5_count=days * 288 + 600,
            page_size=DEFAULT_PAGE_SIZE,
            paper_min_volume=None,
        )
        for symbol in symbols
    )
    return fetch_dataset(
        adapter,
        configs,
        dataset_ref=(
            f"tcr-deriv:{days}d:"
            + ",".join(sorted(str(symbol) for symbol in symbols))
        ),
    )


def recent_trades(
    result: BacktestResult, *, days: int
) -> tuple[tuple[ClosedTrade, ...], datetime]:
    cutoff = result.data_end - timedelta(days=max(int(days), 1))
    trades = tuple(
        trade for trade in result.trades if trade.entry_time >= cutoff
    )
    return trades, cutoff


def build_tcr_summary(
    result: BacktestResult,
    *,
    days: int = DEFAULT_DAYS,
) -> dict[str, Any]:
    trades, cutoff = recent_trades(result, days=days)
    stats = compute_metrics(trades, initial_balance=result.initial_balance)
    breakdowns = compute_breakdowns(trades)
    return {
        "symbols": list(result.metadata.get("symbols", ())),
        "days": int(days),
        "period_start": cutoff.isoformat(),
        "period_end": result.data_end.isoformat(),
        "metrics": stats_to_dict(stats),
        "by_symbol": {
            name: stats_to_dict(group)
            for name, group in sorted(breakdowns["by_symbol"].items())
        },
        "by_session": {
            name: stats_to_dict(group)
            for name, group in sorted(breakdowns["by_session"].items())
        },
        "trades": [
            {
                "entry_time": trade.entry_time.isoformat(),
                "exit_time": trade.exit_time.isoformat(),
                "symbol": trade.symbol,
                "side": trade.side.value,
                "entry_price": str(trade.entry_price),
                "exit_price": str(trade.exit_price),
                "exit_reason": trade.exit_reason,
                "net_pnl": str(trade.net_pnl),
                "r_multiple": trade.r_multiple,
            }
            for trade in trades
        ],
        "rejected": len(result.rejected),
    }


def _fmt(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)


def format_tcr_summary(summary: dict[str, Any]) -> str:
    metrics = summary["metrics"]
    lines = [
        "Aeigis TCR backtest (Deriv closed candles)",
        f"  period             : {summary['period_start']} -> {summary['period_end']}",
        f"  days               : {summary['days']}",
        f"  symbols            : {', '.join(summary['symbols'])}",
        f"  trades             : {metrics['total_trades']}",
        (
            "  wins/losses/be     : "
            f"{metrics['wins']} / {metrics['losses']} / {metrics['breakeven']}"
        ),
        f"  win rate           : {_fmt(metrics['win_rate'])}",
        f"  profit factor      : {_fmt(metrics['profit_factor'])}",
        f"  avg R              : {_fmt(metrics['avg_r'])}",
        f"  net P&L            : {metrics['net_pnl']}",
        f"  max drawdown       : {metrics['max_drawdown']}",
        f"  rejected proposals : {summary['rejected']}",
        "",
        "  per symbol:",
        "  %-12s %7s %6s %8s %8s %10s %8s"
        % ("symbol", "trades", "wins", "winrate", "PF", "net", "avgR"),
    ]
    for symbol, row in summary["by_symbol"].items():
        lines.append(
            "  %-12s %7s %6s %8s %8s %10s %8s"
            % (
                symbol,
                row["total_trades"],
                row["wins"],
                _fmt(row["win_rate"]),
                _fmt(row["profit_factor"]),
                row["net_pnl"],
                _fmt(row["avg_r"]),
            )
        )
    if not summary["by_symbol"]:
        lines.append("  (no trades in the requested window)")
    return "\n".join(lines)


def run_tcr_backtest(
    dataset: MarketDataset,
    config: Optional[BacktestConfig] = None,
    *,
    days: int = DEFAULT_DAYS,
) -> tuple[BacktestResult, dict[str, Any]]:
    cfg = config or BacktestConfig.tcr()
    result = run_backtest(dataset, cfg)
    summary = build_tcr_summary(result, days=days)
    return result, summary


def run_live_tcr_backtest(
    *,
    days: int = DEFAULT_DAYS,
    symbols: Sequence[str] = TCR_SYMBOLS,
    balance: Decimal = Decimal("10000"),
    preset: str = "tcr",
) -> tuple[MarketDataset, BacktestResult, dict[str, Any]]:
    """Fetch live Deriv candles and run the TCR backtest (no orders)."""
    from aeigis.forward.live import build_adapter

    adapter = build_adapter(Venue.DERIV)
    dataset = fetch_tcr_dataset(adapter, symbols=symbols, days=days)
    if preset == "tcr":
        config = BacktestConfig.tcr(initial_balance=balance)
    elif preset == "legacy":
        from aeigis.risk.config import RiskConfig
        from aeigis.smc.config import SMCPresets

        config = BacktestConfig(
            initial_balance=balance,
            smc=SMCPresets.legacy(),
            risk=RiskConfig(risk_per_trade_pct=Decimal("0.5")),
            execution=BacktestConfig().execution.model_copy(
                update={"reward_multiple": Decimal("2.5")}
            ),
        )
    else:
        raise ValueError("preset must be tcr or legacy")
    result, summary = run_tcr_backtest(dataset, config, days=days)
    return dataset, result, summary
