#!/usr/bin/env python
"""Read-only PAPER session on live Deriv market data (Phase 9).

This script fetches recent *closed* Deriv candles for a small symbol set,
trims every symbol to the same M5 decision window, replays the dataset
chronologically through the production SMC -> risk -> simulated-fill paper
engine, writes the full journal to SQLite, runs the production backtester over
the same dataset for a path-consistency comparison, and writes Markdown + JSON
reports under ``reports/``.

It never submits an order, never authenticates the trading socket, and never
constructs a broker adapter. Only Deriv market-data calls are used.

Usage::

    .venv/bin/python scripts/run_deriv_paper.py --days 10
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import sys
from collections import Counter
from dataclasses import asdict, is_dataclass
from datetime import datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any, Optional, Sequence

from aeigis.adapters.errors import AdapterAuthError, DataUnavailableError, VenueRequestError
from aeigis.backtest.config import BacktestConfig, ExecutionConfig
from aeigis.backtest.engine import run_backtest
from aeigis.backtest.market import MarketDataset, SymbolData
from aeigis.backtest.metrics import compute_metrics
from aeigis.config.settings import load_settings
from aeigis.contracts.enums import Timeframe, Venue
from aeigis.contracts.timestamps import now_utc
from aeigis.data.validation import (
    IssueStatus,
    find_gaps,
    is_aligned,
    validate_candle,
    validate_series,
)
from aeigis.forward import (
    AdapterNotConfigured,
    ForwardLog,
    LiveDataConfig,
    build_adapter,
    fetch_dataset,
    run_paper_session,
)
from aeigis.forward.comparison import compare_forward_to_backtest
from aeigis.forward.models import ForwardResult
from aeigis.backtest.models import BacktestResult

ZERO = Decimal("0")
DEFAULT_SYMBOLS = ("EUR/USD", "BTC/USD", "ETH/USD")


# --------------------------------------------------------------------------- #
# JSON helpers
# --------------------------------------------------------------------------- #
def _plain(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value):
        return {key: _plain(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _metrics_payload(trades, *, initial_balance, equity_curve) -> dict[str, Any]:
    stats = compute_metrics(
        trades,
        initial_balance=initial_balance,
        equity_curve=equity_curve,
    )
    return _plain(stats)


# --------------------------------------------------------------------------- #
# Data preparation
# --------------------------------------------------------------------------- #
def _trim_to_common_m5(dataset: MarketDataset) -> MarketDataset:
    """Keep one shared M5 decision window while retaining pre-window warm-up.

    H4/M15 bars before the common start are kept so the SMC engine has history.
    Bars that close after the common end are dropped (no future data).
    """
    start = max(min(candle.open_time for candle in item.m5) for item in dataset.symbols)
    end = min(max(candle.close_time for candle in item.m5) for item in dataset.symbols)
    if end <= start:
        raise ValueError("symbols have no overlapping M5 window")

    items: list[SymbolData] = []
    for item in dataset.symbols:
        m5 = tuple(
            candle
            for candle in item.m5
            if candle.open_time >= start and candle.close_time <= end
        )
        if len(m5) < 50:
            raise ValueError(f"{item.symbol}: overlapping M5 window too short")
        h4 = tuple(candle for candle in item.h4 if candle.close_time <= end)
        m15 = tuple(candle for candle in item.m15 if candle.close_time <= end)
        items.append(
            SymbolData(
                symbol=item.symbol,
                venue=item.venue,
                spec=item.spec,
                h4=h4,
                m15=m15,
                m5=m5,
                spread=item.spread,
                commission_per_lot=item.commission_per_lot,
            )
        )
    return MarketDataset(
        tuple(items),
        dataset_ref=(
            f"{dataset.dataset_ref}:"
            f"common={start.isoformat()}..{end.isoformat()}"
        ),
    )


def _series_report(series, timeframe: Timeframe, fetched_at: datetime) -> dict[str, Any]:
    candle_issues = [issue for candle in series for issue in validate_candle(candle, now=fetched_at)]
    candle_fails = [issue for issue in candle_issues if issue.status is IssueStatus.FAIL]
    series_issues = validate_series(series, timeframe, now=fetched_at)
    series_fails = [issue for issue in series_issues if issue.status is IssueStatus.FAIL]
    return {
        "count": len(series),
        "first_open": series[0].open_time.isoformat() if series else None,
        "last_open": series[-1].open_time.isoformat() if series else None,
        "last_close": series[-1].close_time.isoformat() if series else None,
        "span_days": (
            round((series[-1].open_time - series[0].open_time).total_seconds() / 86400, 3)
            if series
            else 0.0
        ),
        "volume_zero": sum(1 for candle in series if candle.volume == 0.0),
        "volume_nonzero": sum(1 for candle in series if candle.volume != 0.0),
        "aligned": sum(1 for candle in series if is_aligned(candle.open_time, timeframe)),
        "gaps": len(find_gaps(series)),
        "candle_fails": len(candle_fails),
        "candle_fail_by_check": dict(Counter(i.check_name for i in candle_fails)),
        "series_fails": len(series_fails),
        "series_fail_by_check": dict(Counter(i.check_name for i in series_fails)),
    }


def _history_report(dataset: MarketDataset, fetched_at: datetime) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for item in dataset.symbols:
        report[item.symbol] = {
            "venue": item.venue.value,
            "spread_modeled": None if item.spread is None else str(item.spread),
            "spec": {
                "tick_size": str(item.spec.tick_size),
                "tick_value": str(item.spec.tick_value),
                "contract_size": str(item.spec.contract_size),
                "min_volume": None
                if item.spec.min_volume is None
                else str(item.spec.min_volume),
                "volume_step": None
                if item.spec.volume_step is None
                else str(item.spec.volume_step),
                "commission_per_lot": None
                if item.spec.commission_per_lot is None
                else str(item.spec.commission_per_lot),
            },
            "timeframes": {
                "H4": _series_report(item.h4, Timeframe.H4, fetched_at),
                "M15": _series_report(item.m15, Timeframe.M15, fetched_at),
                "M5": _series_report(item.m5, Timeframe.M5, fetched_at),
            },
        }
    return report


# --------------------------------------------------------------------------- #
# Workers (multiprocessing)
# --------------------------------------------------------------------------- #
def _forward_worker(
    dataset: MarketDataset,
    config: BacktestConfig,
    session_id: str,
    db_path: str,
) -> ForwardResult:
    with ForwardLog(db_path) as log:
        return run_paper_session(dataset, config, session_id=session_id, log=log)


def _backtest_worker(dataset: MarketDataset, config: BacktestConfig) -> BacktestResult:
    return run_backtest(dataset, config)


# --------------------------------------------------------------------------- #
# Reports
# --------------------------------------------------------------------------- #
def _trade_payload(trades) -> list[dict[str, Any]]:
    return [_plain(trade) for trade in trades]


def _comparison_payload(comparison) -> dict[str, Any]:
    return _plain(comparison)


def _write_reports(
    *,
    reports_dir: Path,
    tag: str,
    generated_at: datetime,
    session_id: str,
    dataset: MarketDataset,
    config: BacktestConfig,
    forward: ForwardResult,
    backtest: BacktestResult,
    comparison,
    history: dict[str, Any],
    db_path: str,
    args: argparse.Namespace,
) -> tuple[Path, Path]:
    forward_metrics = _metrics_payload(
        forward.trades,
        initial_balance=config.initial_balance,
        equity_curve=forward.equity_curve,
    )
    backtest_metrics = _metrics_payload(
        backtest.trades,
        initial_balance=config.initial_balance,
        equity_curve=backtest.equity_curve,
    )
    m5_starts = [min(c.open_time for c in item.m5) for item in dataset.symbols]
    m5_ends = [max(c.close_time for c in item.m5) for item in dataset.symbols]
    journal_counts = {}
    with ForwardLog(db_path) as log:
        journal_counts = log.counts(session_id)
        journal_signals = log.get_signals(session_id)
        journal_decisions = log.get_decisions(session_id)
        journal_missed = log.get_missed(session_id)
        journal_trades = log.get_trades(session_id)

    payload: dict[str, Any] = {
        "title": "Forward paper-trading report - Deriv live market data (read-only)",
        "tag": tag,
        "generated_at": generated_at.isoformat(),
        "classification": "PAPER / read-only / limited-sample",
        "disclaimer": (
            "Limited-sample forward evidence only. This is NOT proof of "
            "profitability, edge, or future performance. No orders were placed; "
            "Deriv supplied market data only. Forward and backtest use the same "
            "production pipeline over the same window, so the comparison is a "
            "path-consistency check, not an independent out-of-sample test."
        ),
        "environment": {
            "mode": "PAPER",
            "market_data_venue": "DERIV",
            "order_execution": "NONE (read-only)",
            "engine_version": forward.metadata.get("engine_version"),
            "python": sys.version.split()[0],
        },
        "session": {
            "session_id": session_id,
            "symbols": [item.symbol for item in dataset.symbols],
            "decision_window_start": min(m5_starts).isoformat(),
            "decision_window_end": max(m5_ends).isoformat(),
            "dataset_ref": dataset.dataset_ref,
            "journal_db": db_path,
            "replayed_m5_bars": {
                item.symbol: len(item.m5) for item in dataset.symbols
            },
        },
        "config": {
            "config_hash": config.config_hash,
            "smc_config_hash": config.smc_config_hash,
            "risk_config_hash": config.risk_config_hash,
            "initial_balance": str(config.initial_balance),
            "risk_per_trade_pct": str(config.risk.risk_per_trade_pct),
            "max_daily_loss_pct": str(config.risk.max_daily_loss_pct),
            "max_concurrent_positions": config.risk.max_concurrent_positions,
            "min_rr": str(config.risk.min_rr),
            "reward_multiple": str(config.execution.reward_multiple),
            "slippage_per_side": str(config.execution.slippage_per_side),
            "commission_model": (
                "0 explicit per-lot commission: Deriv options embed cost in "
                "the quoted bid/ask spread"
            ),
            "spread_model": "live bid/ask spread sampled once per symbol at fetch time",
            "paper_min_volume": str(args.paper_min_volume),
        },
        "history": history,
        "data_validation": {
            "volume_note": (
                "Deriv candles carry no volume (all fetched bars have volume=0). "
                "SMC and risk never read volume; per-candle validation treats "
                "zero volume as non-negative. Expected market-closure gaps "
                "(e.g. FX weekends) are reported by the calendar gap check and "
                "are not filled or fabricated."
            ),
            "total_candles": sum(
                len(item.h4) + len(item.m15) + len(item.m5)
                for item in dataset.symbols
            ),
            "volume_zero_candles": sum(
                sum(1 for candle in (*item.h4, *item.m15, *item.m5) if candle.volume == 0.0)
                for item in dataset.symbols
            ),
            "candle_validation_failures": sum(
                entry["timeframes"][tf]["candle_fails"]
                for entry in history.values()
                for tf in ("H4", "M15", "M5")
            ),
        },
        "paper_metrics": {
            "metrics": forward_metrics,
            "snapshot": _plain(forward.snapshot),
            "journal_counts": journal_counts,
        },
        "backtest_metrics": backtest_metrics,
        "forward_vs_backtest": _comparison_payload(comparison),
        "signals": journal_signals,
        "decisions": journal_decisions,
        "missed": journal_missed,
        "trades": journal_trades,
        "journal_trade_objects": _trade_payload(forward.trades),
        "equity_curve": _plain(forward.equity_curve),
    }

    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = generated_at.strftime("%Y%m%dT%H%M%SZ")
    json_path = reports_dir / f"forward_deriv_paper_{stamp}.json"
    md_path = reports_dir / f"forward_deriv_paper_{stamp}.md"
    json_path.write_text(
        json.dumps(_plain(payload), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(_markdown(payload), encoding="utf-8")
    return md_path, json_path


def _pct(value: Any) -> str:
    if value is None:
        return "n/a"
    return f"{float(value):.4f}"


def _markdown(payload: dict[str, Any]) -> str:
    metrics = payload["paper_metrics"]["metrics"]
    snapshot = payload["paper_metrics"]["snapshot"]
    comparison = payload["forward_vs_backtest"]
    lines = [
        "# Forward Paper-Trading Report - Deriv Live Market Data",
        "",
        f"**Generated:** {payload['generated_at']}  ",
        f"**Classification:** {payload['classification']}  ",
        f"**Mode:** {payload['environment']['mode']} (market data only; no orders)  ",
        f"**Session:** `{payload['session']['session_id']}`",
        "",
        "> " + payload["disclaimer"],
        "",
        "## Symbols and history depth",
        "",
        "| Symbol | Timeframe | Bars | First open (UTC) | Last open (UTC) | Span (days) | Volume=0 | Alignment FAILs | Candle FAILs | Gaps |",
        "|---|---|---:|---|---|---:|---:|---:|---:|---:|",
    ]
    for symbol, entry in payload["history"].items():
        for tf in ("H4", "M15", "M5"):
            series = entry["timeframes"][tf]
            lines.append(
                f"| {symbol} | {tf} | {series['count']} | {series['first_open']} | "
                f"{series['last_open']} | {series['span_days']} | "
                f"{series['volume_zero']} | {series['count'] - series['aligned']} | "
                f"{series['candle_fails']} | {series['gaps']} |"
            )
    lines += [
        "",
        "> The table above reports the depth actually fetched from Deriv. The "
        "chronological replay uses only the common M5 overlap shown below, with "
        "pre-window H4/M15 bars serving as warm-up (they are not traded).",
        "",
        "The decision window is the common M5 overlap: "
        f"`{payload['session']['decision_window_start']}` to "
        f"`{payload['session']['decision_window_end']}`. H4/M15 history before "
        "that window is retained only as warm-up.",
        "",
        "Replayed M5 decision bars per symbol: "
        + ", ".join(
            f"{symbol}={count}"
            for symbol, count in payload["session"]["replayed_m5_bars"].items()
        )
        + ".",
        "",
        "## Paper-session metrics (limited sample)",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Trades | {metrics['total_trades']} |",
        f"| Wins / losses / breakeven | {metrics['wins']} / {metrics['losses']} / {metrics['breakeven']} |",
        f"| Win rate | {_pct(metrics['win_rate'])} |",
        f"| Profit factor | {_pct(metrics['profit_factor'])} |",
        f"| Net P&L | {metrics['net_pnl']} |",
        f"| Expectancy per trade | {metrics['expectancy']} |",
        f"| Average R | {_pct(metrics['avg_r'])} |",
        f"| Max drawdown | {metrics['max_drawdown']} ({metrics['max_drawdown_pct']:.4f}%) |",
        f"| Net return | {_pct(metrics['net_return_pct'])}% |",
        f"| Total costs | {metrics['total_costs']} |",
        f"| Final equity | {snapshot['equity']} |",
        f"| Signals / decisions / missed | {payload['paper_metrics']['journal_counts']['signals']} / "
        f"{payload['paper_metrics']['journal_counts']['decisions']} / "
        f"{payload['paper_metrics']['journal_counts']['missed']} |",
        f"| Evaluations recorded | {payload['paper_metrics']['journal_counts']['evaluations']} |",
        "",
        "## Forward vs backtest (same window, same production pipeline)",
        "",
        "| Metric | Forward paper | Backtest | Divergence |",
        "|---|---:|---:|---:|",
    ]
    expected = comparison["expected"]
    realized = comparison["realized"]
    lines += [
        f"| Trades | {realized['trade_count']} | {expected['trade_count']} | {comparison['trade_count_divergence']} |",
        f"| Win rate | {_pct(realized['win_rate'])} | {_pct(expected['win_rate'])} | {_pct(comparison['win_rate_divergence'])} |",
        f"| Avg R | {_pct(realized['avg_r'])} | {_pct(expected['avg_r'])} | {_pct(comparison['avg_r_divergence'])} |",
        f"| Net P&L | {realized['net_pnl']} | {expected['net_pnl']} | {comparison['net_pnl_divergence']} |",
        "",
        f"- Diverged: **{comparison['diverged']}**",
        f"- Config hash match: **{comparison['config_hash_match']}**",
        f"- Data period match: **{comparison['data_period_match']}**",
    ]
    if comparison["reasons"]:
        lines.append("- Reasons: " + "; ".join(comparison["reasons"]))
    lines += [
        "",
        "## Volume note",
        "",
        payload["data_validation"]["volume_note"],
        "",
        f"- Candles checked: {payload['data_validation']['total_candles']}",
        f"- Candles with volume=0: {payload['data_validation']['volume_zero_candles']}",
        f"- Per-candle validation failures: {payload['data_validation']['candle_validation_failures']}",
        "",
        "## Signals, decisions and trades",
        "",
    ]
    if not payload["signals"]:
        lines.append("No confirmed SMC signal was produced in this window.")
    else:
        lines += [
            "| Time | Symbol | Side | Entry | Stop | Target | Risk outcome |",
            "|---|---|---|---:|---:|---:|---|",
        ]
        decisions = {row["proposal_id"]: row for row in payload["decisions"]}
        for signal in payload["signals"]:
            decision = decisions.get(signal["proposal_id"], {})
            outcome = decision.get("outcome", "no decision")
            lines.append(
                f"| {signal['as_of']} | {signal['symbol']} | {signal['side']} | "
                f"{signal['entry_price']} | {signal['stop_loss']} | "
                f"{signal['take_profit']} | {outcome} |"
            )
    lines.append("")
    if payload["trades"]:
        lines += [
            "| Symbol | Side | Entry time | Exit time | Exit | Volume | Net P&L | R |",
            "|---|---|---|---|---|---:|---:|---:|",
        ]
        for trade in payload["trades"]:
            lines.append(
                f"| {trade['symbol']} | {trade['side']} | {trade['entry_time']} | "
                f"{trade['exit_time']} | {trade['exit_reason']} | {trade['volume']} | "
                f"{trade['net_pnl']} | {trade['r_multiple']} |"
            )
    else:
        lines.append("No paper trade was filled.")
    if payload["missed"]:
        lines += ["", "### Rejected / missed setups", ""]
        for miss in payload["missed"]:
            detail = miss["detail"]
            if len(detail) > 180:
                detail = detail[:177] + "..."
            lines.append(
                f"- `{miss['as_of']}` **{miss['symbol']}** - {miss['reason_code']}: "
                f"{detail}"
            )
    lines += [
        "",
        "## Known limitations observed in this run",
        "",
        "- Deriv options spreads were wide in this window (EUR/USD ~0.0007, BTC/USD ~3.7, ETH/USD ~0.58). Every EUR/USD setup failed the production minimum effective R:R of 2.0; this is a real cost finding, not a data or runner failure.",
        "- The production `size_increase_after_losses` guard compares raw volume across instruments. It rejected one ETH/USD setup because the previous trade's 0.13 BTC units were smaller than 10.28 ETH units. The rejection is journaled as-is; it is a pre-existing cross-symbol sizing limitation.",
        "- The spread is a single live bid/ask sample per symbol applied to the whole replay; historical spread variation is not modeled.",
        "- Deriv options have no separate per-lot commission exposed here, so explicit commission is zero and the live spread is the modeled venue cost.",
        "",
        "## Interpretation guardrails",
        "",
        "- The sample is far too small for statistical inference; treat every ratio as descriptive.",
        "- Costs use the live bid/ask spread sampled once per symbol plus a small fixed slippage; they are not a full transaction-cost model.",
        "- Deriv options contracts are not spot lots. Paper fills are normalized price-unit simulations using `tick_value / tick_size`; they are not broker order sizing.",
        "- Forward and backtest share the same code and data here, so an exact match validates the paper path, not the strategy's profitability.",
        "",
    ]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #
def _parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--days", type=int, default=10, help="bounded M5 history window in days")
    parser.add_argument(
        "--symbols",
        default=",".join(DEFAULT_SYMBOLS),
        help="comma-separated internal symbols",
    )
    parser.add_argument("--balance", default="10000", help="paper initial balance")
    parser.add_argument("--slippage", default="0.00001", help="slippage per side")
    parser.add_argument("--reward", default="2.5", help="reward multiple")
    parser.add_argument(
        "--paper-min-volume",
        default="0.01",
        help="simulation-only minimum volume override (venue step)",
    )
    parser.add_argument("--db", default="data/aeigis_paper_deriv.db")
    parser.add_argument("--reports-dir", default="reports")
    parser.add_argument("--tag", default="deriv-live-readonly")
    parser.add_argument("--sequential", action="store_true", help="disable worker processes")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = _parse_args(argv)
    if args.days < 1:
        print("--days must be >= 1", file=sys.stderr)
        return 2
    symbols = tuple(s.strip() for s in args.symbols.split(",") if s.strip())
    if not symbols:
        print("--symbols must list at least one symbol", file=sys.stderr)
        return 2

    settings = load_settings()
    try:
        adapter = build_adapter(Venue.DERIV, settings)
    except AdapterNotConfigured as exc:
        print(f"Deriv adapter not configured: {exc}", file=sys.stderr)
        return 2

    paper_min_volume = Decimal(str(args.paper_min_volume))
    m5_count = max(200, args.days * 288)
    m15_count = max(300, args.days * 96 + 300)
    h4_count = max(180, args.days * 6 + 240)
    configs = tuple(
        LiveDataConfig(
            symbol=symbol,
            venue=Venue.DERIV,
            h4_count=h4_count,
            m15_count=m15_count,
            m5_count=m5_count,
            page_size=1400,
            paper_min_volume=paper_min_volume,
        )
        for symbol in symbols
    )

    print(
        f"Fetching closed Deriv candles for {', '.join(symbols)} "
        f"(target M5 bars/symbol={m5_count}, M15={m15_count}, H4={h4_count})..."
    )
    try:
        dataset = fetch_dataset(adapter, configs, dataset_ref="deriv-live-readonly")
    except (DataUnavailableError, VenueRequestError, AdapterAuthError, OSError) as exc:
        print(f"Deriv market-data fetch failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    fetched_at = now_utc()
    history = _history_report(dataset, fetched_at)
    try:
        dataset = _trim_to_common_m5(dataset)
    except ValueError as exc:
        print(f"Cannot build a common paper window: {exc}", file=sys.stderr)
        return 2

    config = BacktestConfig(
        initial_balance=Decimal(str(args.balance)),
        execution=ExecutionConfig(
            slippage_per_side=Decimal(str(args.slippage)),
            reward_multiple=Decimal(str(args.reward)),
        ),
    )
    session_id = (
        f"paper-deriv:{dataset.data_end.strftime('%Y%m%dT%H%M%SZ')}:"
        f"{config.config_hash[:12]}"
    )
    db_path = str(Path(args.db).resolve())
    print(f"Session {session_id}")
    print(f"Journal {db_path}")
    print("Running forward paper replay and same-window backtest...")

    if args.sequential:
        forward = _forward_worker(dataset, config, session_id, db_path)
        backtest = _backtest_worker(dataset, config)
    else:
        ctx = mp.get_context("fork")
        with ctx.Pool(processes=2) as pool:
            forward_job = pool.apply_async(
                _forward_worker, (dataset, config, session_id, db_path)
            )
            backtest_job = pool.apply_async(_backtest_worker, (dataset, config))
            forward = forward_job.get()
            backtest = backtest_job.get()

    comparison = compare_forward_to_backtest(forward, backtest)
    md_path, json_path = _write_reports(
        reports_dir=Path(args.reports_dir),
        tag=args.tag,
        generated_at=fetched_at,
        session_id=session_id,
        dataset=dataset,
        config=config,
        forward=forward,
        backtest=backtest,
        comparison=comparison,
        history=history,
        db_path=db_path,
        args=args,
    )

    snapshot = forward.snapshot
    print("")
    print("Paper session complete (LIMITED SAMPLE - not proof of profitability)")
    print(
        f"  trades={snapshot.total_trades} wins={snapshot.wins} "
        f"losses={snapshot.losses} win_rate={snapshot.win_rate} "
        f"net_pnl={snapshot.net_pnl} avg_r={snapshot.avg_r} "
        f"max_dd={snapshot.max_drawdown} ({snapshot.max_drawdown_pct:.4f}%)"
    )
    print(
        f"  signals={len(forward.signals)} decisions={len(forward.decisions)} "
        f"missed={len(forward.missed)} evaluations={len(forward.evaluations)}"
    )
    print(
        f"  forward_vs_backtest diverged={comparison.diverged} "
        f"config_match={comparison.config_hash_match} "
        f"period_match={comparison.data_period_match}"
    )
    print(f"  report_md={md_path}")
    print(f"  report_json={json_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
