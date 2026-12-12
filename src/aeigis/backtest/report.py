"""Deterministic JSON + Markdown report generation (no images, no clock reads).

The report embeds everything needed to reproduce a run: engine/code/git version,
strategy + risk + backtest config hashes, data period, dataset reference and the
full trade/rejection ledger.
"""
from __future__ import annotations

import json
import subprocess
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Optional

from aeigis.backtest.market import MarketDataset
from aeigis.backtest.metrics import (
    TradeStats,
    compute_baseline,
    compute_breakdowns,
    compute_metrics,
    stats_to_dict,
)
from aeigis.backtest.models import (
    BacktestResult,
    ClosedTrade,
    EquityPoint,
    RejectedProposal,
)


def _detect_code_version() -> str:
    from aeigis import __version__

    return __version__


def _detect_git_commit() -> Optional[str]:
    repo = Path(__file__).resolve().parents[3]
    try:
        completed = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=repo,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    commit = completed.stdout.strip()
    return commit or None


def _iso(value: datetime) -> str:
    return value.isoformat()


def _enum(value: object) -> object:
    return value.value if isinstance(value, Enum) else value


def _trade_dict(trade: ClosedTrade) -> dict[str, Any]:
    data = asdict(trade)
    result: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, Decimal):
            result[key] = str(value)
        elif isinstance(value, datetime):
            result[key] = _iso(value)
        elif isinstance(value, Enum):
            result[key] = value.value
        else:
            result[key] = value
    return result


def _rejected_dict(item: RejectedProposal) -> dict[str, Any]:
    data = asdict(item)
    result: dict[str, Any] = {}
    for key, value in data.items():
        if isinstance(value, Decimal):
            result[key] = str(value)
        elif isinstance(value, datetime):
            result[key] = _iso(value)
        elif isinstance(value, Enum):
            result[key] = value.value
        else:
            result[key] = value
    return result


def _equity_dict(point: EquityPoint) -> dict[str, Any]:
    return {
        "time": _iso(point.time),
        "balance": str(point.balance),
        "equity": str(point.equity),
        "open_positions": point.open_positions,
        "realized_pnl": str(point.realized_pnl),
        "drawdown_pct": point.drawdown_pct,
    }


def _breakdowns_dict(
    breakdowns: dict[str, dict[str, TradeStats]]
) -> dict[str, dict[str, dict[str, Any]]]:
    return {
        dimension: {
            group: stats_to_dict(stats)
            for group, stats in sorted(groups.items())
        }
        for dimension, groups in sorted(breakdowns.items())
    }


def build_report(
    result: BacktestResult,
    dataset: MarketDataset,
    *,
    code_version: Optional[str] = None,
    git_commit: Optional[str] = None,
    include_equity_curve: bool = True,
) -> dict[str, Any]:
    metrics = compute_metrics(
        result.trades,
        initial_balance=result.initial_balance,
        equity_curve=result.equity_curve,
    )
    breakdowns = compute_breakdowns(result.trades)
    baseline = compute_baseline(dataset)
    baseline_return = baseline.get("portfolio_return_pct")
    excess = (
        metrics.net_return_pct - baseline_return
        if metrics.net_return_pct is not None and baseline_return is not None
        else None
    )
    metadata = {
        "engine_version": result.metadata.get("engine_version"),
        "smc_engine_version": result.metadata.get("smc_engine_version"),
        "code_version": code_version or _detect_code_version(),
        "git_commit": (
            git_commit if git_commit is not None else _detect_git_commit()
        ),
        "config_hash": result.config_hash,
        "smc_config_hash": result.metadata.get("smc_config_hash"),
        "risk_config_hash": result.metadata.get("risk_config_hash"),
        "dataset_ref": result.dataset_ref,
        "data_period": {
            "start": _iso(result.data_start),
            "end": _iso(result.data_end),
        },
        "symbols": list(result.metadata.get("symbols", ())),
        "initial_balance": str(result.initial_balance),
        "final_balance": str(result.final_balance),
        "final_equity": str(result.final_equity),
        "costs_included": True,
        "swap_funding_included": True,
        "sharpe_sortino_basis": "per-trade return, not annualised",
    }
    report: dict[str, Any] = {
        "metadata": metadata,
        "metrics": stats_to_dict(metrics),
        "breakdowns": _breakdowns_dict(breakdowns),
        "baseline": baseline,
        "comparison": {
            "strategy_net_return_pct": metrics.net_return_pct,
            "baseline_portfolio_return_pct": baseline_return,
            "excess_return_pct": excess,
        },
        "rejected": [_rejected_dict(item) for item in result.rejected],
        "trades": [_trade_dict(trade) for trade in result.trades],
    }
    if include_equity_curve:
        report["equity_curve"] = [
            _equity_dict(point) for point in result.equity_curve
        ]
    return report


def report_json(report: dict[str, Any]) -> str:
    return (
        json.dumps(report, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    )


def _fmt(value: object) -> str:
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


def _metrics_table(metrics: dict[str, Any]) -> str:
    rows = [
        ("Total trades", metrics.get("total_trades")),
        ("Wins / losses / breakeven", (
            f"{metrics.get('wins')} / {metrics.get('losses')} / "
            f"{metrics.get('breakeven')}"
        )),
        ("Win rate", _fmt(metrics.get("win_rate"))),
        ("Profit factor", _fmt(metrics.get("profit_factor"))),
        ("Net P&L", _fmt(metrics.get("net_pnl"))),
        ("Gross profit", _fmt(metrics.get("gross_profit"))),
        ("Gross loss", _fmt(metrics.get("gross_loss"))),
        ("Average win", _fmt(metrics.get("avg_win"))),
        ("Average loss", _fmt(metrics.get("avg_loss"))),
        ("Expectancy", _fmt(metrics.get("expectancy"))),
        ("Average R", _fmt(metrics.get("avg_r"))),
        ("Max consecutive wins", metrics.get("max_consecutive_wins")),
        ("Max consecutive losses", metrics.get("max_consecutive_losses")),
        ("Max drawdown", _fmt(metrics.get("max_drawdown"))),
        ("Max drawdown %", _fmt(metrics.get("max_drawdown_pct"))),
        ("Recovery factor", _fmt(metrics.get("recovery_factor"))),
        ("Sharpe (per trade)", _fmt(metrics.get("sharpe"))),
        ("Sortino (per trade)", _fmt(metrics.get("sortino"))),
        ("Net return %", _fmt(metrics.get("net_return_pct"))),
        ("Commission costs", _fmt(metrics.get("commission_costs"))),
        ("Spread + slippage costs", _fmt(metrics.get("spread_slippage_costs"))),
        ("Swap + funding costs", _fmt(metrics.get("swap_costs"))),
        ("Total costs", _fmt(metrics.get("total_costs"))),
        ("Net before swap", _fmt(metrics.get("net_before_swap"))),
        ("Net after swap", _fmt(metrics.get("net_after_swap"))),
    ]
    lines = ["| Metric | Value |", "|---|---|"]
    lines.extend(f"| {name} | {value} |" for name, value in rows)
    return "\n".join(lines)


def _breakdown_table(groups: dict[str, dict[str, Any]]) -> str:
    lines = [
        "| Group | Trades | Win rate | Profit factor | Net P&L | Avg R | Max DD |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, metrics in sorted(groups.items()):
        lines.append(
            "| {name} | {trades} | {wr} | {pf} | {pnl} | {rr} | {dd} |".format(
                name=name,
                trades=metrics.get("total_trades"),
                wr=_fmt(metrics.get("win_rate")),
                pf=_fmt(metrics.get("profit_factor")),
                pnl=_fmt(metrics.get("net_pnl")),
                rr=_fmt(metrics.get("avg_r")),
                dd=_fmt(metrics.get("max_drawdown")),
            )
        )
    return "\n".join(lines)


def render_markdown(report: dict[str, Any]) -> str:
    metadata = report["metadata"]
    lines: list[str] = []
    lines.append("# Aeigis Backtest Report")
    lines.append("")
    lines.append("## Reproducibility")
    lines.append("")
    lines.append("| Field | Value |")
    lines.append("|---|---|")
    for key in (
        "engine_version",
        "smc_engine_version",
        "code_version",
        "git_commit",
        "config_hash",
        "smc_config_hash",
        "risk_config_hash",
        "dataset_ref",
        "initial_balance",
        "final_balance",
        "final_equity",
    ):
        lines.append(f"| {key} | {_fmt(metadata.get(key))} |")
    period = metadata["data_period"]
    lines.append(f"| data_start | {period['start']} |")
    lines.append(f"| data_end | {period['end']} |")
    lines.append(f"| symbols | {', '.join(metadata['symbols'])} |")
    lines.append("")
    lines.append("## Headline metrics")
    lines.append("")
    lines.append(_metrics_table(report["metrics"]))
    lines.append("")
    lines.append(
        "Sharpe and Sortino use per-trade returns (`net_pnl / equity_at_entry`) "
        "and are **not annualised**. All results include spread, slippage, "
        "commission and configured swap/funding costs; net after swap equals "
        "the headline net P&L."
    )
    lines.append("")
    lines.append("## Baseline comparison")
    lines.append("")
    baseline = report["baseline"]
    lines.append(f"Baseline: `{baseline.get('name')}` (long-only buy and hold)")
    lines.append("")
    lines.append("| Symbol | Start close | End close | Return % |")
    lines.append("|---|---|---|---|")
    for symbol, values in sorted(baseline.get("per_symbol", {}).items()):
        lines.append(
            "| {symbol} | {start} | {end} | {ret} |".format(
                symbol=symbol,
                start=_fmt(values.get("start_close")),
                end=_fmt(values.get("end_close")),
                ret=_fmt(values.get("return_pct")),
            )
        )
    comparison = report["comparison"]
    lines.append("")
    lines.append(
        "- Strategy net return: "
        f"{_fmt(comparison.get('strategy_net_return_pct'))}%"
    )
    lines.append(
        "- Baseline portfolio return: "
        f"{_fmt(comparison.get('baseline_portfolio_return_pct'))}%"
    )
    lines.append(
        f"- Excess return: {_fmt(comparison.get('excess_return_pct'))}%"
    )
    lines.append("")
    lines.append("## Breakdowns")
    titles = {
        "by_symbol": "By symbol",
        "by_timeframe": "By timeframe",
        "by_session": "By session",
        "by_regime": "By regime",
        "by_side": "Long vs short",
    }
    for dimension, title in titles.items():
        groups = report["breakdowns"].get(dimension, {})
        lines.append("")
        lines.append(f"### {title}")
        lines.append("")
        lines.append(_breakdown_table(groups))
    lines.append("")
    lines.append("## Rejected proposals")
    lines.append("")
    rejected = report.get("rejected", [])
    if not rejected:
        lines.append("No proposals were rejected by the risk engine.")
    else:
        lines.append("| Time | Symbol | Side | Failed checks |")
        lines.append("|---|---|---|---|")
        for item in rejected:
            lines.append(
                "| {time} | {symbol} | {side} | {checks} |".format(
                    time=item["time"],
                    symbol=item["symbol"],
                    side=item["side"],
                    checks=", ".join(item.get("failed_checks", [])),
                )
            )
    lines.append("")
    lines.append("## Trades")
    lines.append("")
    trades = report.get("trades", [])
    if not trades:
        lines.append("No trades were executed.")
    else:
        lines.append(
            "| Entry | Exit | Symbol | Side | Vol | Entry | Exit | Reason | "
            "Net P&L | R | Session | Regime |"
        )
        lines.append(
            "|---|---|---|---|---|---|---|---|---|---|---|---|"
        )
        for trade in trades:
            lines.append(
                "| {entry} | {exit} | {symbol} | {side} | {volume} | "
                "{entry_price} | {exit_price} | {reason} | {net} | {r} | "
                "{session} | {regime} |".format(
                    entry=trade["entry_time"],
                    exit=trade["exit_time"],
                    symbol=trade["symbol"],
                    side=trade["side"],
                    volume=trade["volume"],
                    entry_price=trade["entry_price"],
                    exit_price=trade["exit_price"],
                    reason=trade["exit_reason"],
                    net=trade["net_pnl"],
                    r=_fmt(trade.get("r_multiple")),
                    session=trade["session"],
                    regime=trade["regime"],
                )
            )
    lines.append("")
    return "\n".join(lines)


def write_report(
    report: dict[str, Any],
    json_path: str | Path,
    markdown_path: str | Path,
) -> tuple[Path, Path]:
    json_file = Path(json_path)
    markdown_file = Path(markdown_path)
    json_file.write_text(report_json(report), encoding="utf-8")
    markdown_file.write_text(render_markdown(report), encoding="utf-8")
    return json_file, markdown_file
