"""Aggregate the accumulated evidence ledger into a track-record report.

Metrics are computed with the production backtest helpers
(``compute_metrics`` / ``compute_breakdowns``) over the closed paper trades, so
win rate, profit factor, average R, drawdown and swap accounting cannot drift
from the rest of the system.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from decimal import Decimal
from typing import Any, Callable, Optional, Sequence

from aeigis.backtest.metrics import (
    TradeStats,
    compute_breakdowns,
    compute_metrics,
    stats_to_dict,
)
from aeigis.backtest.models import ClosedTrade
from aeigis.contracts.timestamps import now_utc
from aeigis.evidence.store import EvidenceStore, closed_trade_from_row

ZERO = Decimal("0")


def _group(
    trades: Sequence[ClosedTrade], key: Callable[[ClosedTrade], str]
) -> dict[str, dict[str, Any]]:
    buckets: dict[str, list[ClosedTrade]] = {}
    for trade in trades:
        buckets.setdefault(key(trade), []).append(trade)
    return {
        name: _summary_row(compute_metrics(bucket))
        for name, bucket in sorted(buckets.items())
    }


def _summary_row(stats: TradeStats) -> dict[str, Any]:
    return {
        "trades": stats.total_trades,
        "wins": stats.wins,
        "losses": stats.losses,
        "win_rate": stats.win_rate,
        "profit_factor": stats.profit_factor,
        "avg_r": stats.avg_r,
        "net_pnl": str(stats.net_pnl),
        "net_after_swap": str(stats.net_after_swap),
        "swap_costs": str(stats.swap_costs),
        "max_drawdown": str(stats.max_drawdown),
    }


def build_report(
    store: EvidenceStore,
    *,
    initial_balance: Decimal = Decimal("10000"),
    generated_at: Optional[datetime] = None,
) -> dict[str, Any]:
    """Build a JSON-friendly summary of all recorded evidence."""
    generated = (generated_at or now_utc()).isoformat()
    evals = store.evaluations()
    trade_rows = store.all_trades()
    closed = [
        closed_trade_from_row(row)
        for row in trade_rows
        if row["status"] == "CLOSED"
    ]
    closed.sort(key=lambda trade: (trade.exit_time, trade.trade_id))
    open_rows = [row for row in trade_rows if row["status"] == "OPEN"]
    counts = store.counts()

    stats = compute_metrics(
        closed,
        initial_balance=Decimal(str(initial_balance)),
    )
    decisions = Counter(str(row["decision"]) for row in evals)
    setup_count = sum(1 for row in evals if int(row["setup_found"]) == 1)
    breakdowns = compute_breakdowns(closed)
    metadata = store.metadata()

    report = {
        "generated_at": generated,
        "initial_balance": str(initial_balance),
        "scans": counts["evaluations"],
        "evaluations": counts["evaluations"],
        "first_evaluation": metadata["first_evaluation"],
        "last_evaluation": metadata["last_evaluation"],
        "last_trade_update": metadata["last_trade_update"],
        "setups": setup_count,
        "no_setup": counts["evaluations"] - setup_count,
        "decisions": {
            "TRADE": decisions.get("TRADE", 0),
            "NO_TRADE": decisions.get("NO_TRADE", 0),
            "REJECTED": decisions.get("REJECTED", 0),
        },
        "paper_trades": {
            "total": counts["paper_trades"],
            "open": counts["open_trades"],
            "closed": counts["closed_trades"],
        },
        "metrics": stats_to_dict(stats),
        "net_after_swap": str(stats.net_after_swap),
        "net_before_swap": str(stats.net_before_swap),
        "swap_costs": str(stats.swap_costs),
        "breakdown": {
            "by_symbol": {
                name: _summary_row(values)
                for name, values in breakdowns["by_symbol"].items()
            },
            "by_session": {
                name: _summary_row(values)
                for name, values in breakdowns["by_session"].items()
            },
            "by_setup": _group(closed, lambda trade: trade.setup_id),
        },
        "open_trades": [
            {
                "symbol": row["symbol"],
                "setup_id": row["setup_id"],
                "side": row["side"],
                "entry_time": row["entry_time"],
                "entry_price": row["entry_price"],
                "stop_loss": row["stop_loss"],
                "take_profit": row["take_profit"],
                "volume": row["volume"],
                "last_price": row["last_price"],
                "last_checked": row["last_checked"],
            }
            for row in open_rows
        ],
        "disclaimer": (
            "Forward PAPER evidence only. Deriv supplied market data; no orders "
            "were placed. Small samples are not proof of profitability or edge."
        ),
    }
    return report


def format_report(report: dict[str, Any]) -> str:
    """Render a compact human-readable report for the CLI."""
    metrics = report["metrics"]
    lines = [
        "Aeigis forward PAPER evidence report",
        f"  generated_at       : {report['generated_at']}",
        f"  evaluations/scans  : {report['evaluations']}",
        f"  setups             : {report['setups']} (no setup: {report['no_setup']})",
        (
            "  decisions          : TRADE={TRADE} NO_TRADE={NO_TRADE} "
            "REJECTED={REJECTED}".format(**report["decisions"])
        ),
        (
            "  paper trades       : total={total} open={open} closed={closed}".format(
                **report["paper_trades"]
            )
        ),
        f"  trades (closed)    : {metrics['total_trades']}",
        f"  wins/losses/be     : {metrics['wins']} / {metrics['losses']} / {metrics['breakeven']}",
        f"  win rate           : {_fmt(metrics['win_rate'])}",
        f"  profit factor      : {_fmt(metrics['profit_factor'])}",
        f"  avg R              : {_fmt(metrics['avg_r'])}",
        f"  net P&L            : {metrics['net_pnl']}",
        f"  net after swap     : {report['net_after_swap']}",
        f"  net before swap    : {report['net_before_swap']}",
        f"  swap costs         : {report['swap_costs']}",
        f"  max drawdown       : {metrics['max_drawdown']} ({_fmt(metrics['max_drawdown_pct'])}%)",
        f"  expectancy/trade   : {metrics['expectancy']}",
        f"  recovery factor    : {_fmt(metrics['recovery_factor'])}",
        f"  net return         : {_fmt(metrics['net_return_pct'])}%",
    ]
    for label in ("by_symbol", "by_session", "by_setup"):
        rows = report["breakdown"][label]
        lines.append("")
        lines.append(f"  {label}:")
        if not rows:
            lines.append("    (none)")
            continue
        lines.append(
            "    %-28s %6s %6s %8s %8s %8s"
            % ("name", "trades", "wins", "winrate", "net", "avg_r")
        )
        for name, row in rows.items():
            lines.append(
                "    %-28s %6s %6s %8s %8s %8s"
                % (
                    name[:28],
                    row["trades"],
                    row["wins"],
                    _fmt(row["win_rate"]),
                    row["net_pnl"],
                    _fmt(row["avg_r"]),
                )
            )
    if report["open_trades"]:
        lines.append("")
        lines.append("  open paper trades:")
        for trade in report["open_trades"]:
            lines.append(
                "    {symbol} {side} entry={entry_price} sl={stop_loss} "
                "tp={take_profit} size={volume} mark={last_price}".format(**trade)
            )
    lines.append("")
    lines.append("  " + report["disclaimer"])
    return "\n".join(lines)


def _fmt(value: Any) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.4f}"
    return str(value)
