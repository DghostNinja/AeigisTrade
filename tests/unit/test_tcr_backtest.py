"""TCR backtest dedupe, one-trade-per-setup and report schema tests."""
from __future__ import annotations

import json

from aeigis.backtest import run_backtest
from aeigis.backtest.tcr_runner import build_tcr_summary
from tests.unit.backtest_fixtures import (
    WIN_ROWS,
    signal_config,
    signal_dataset,
)

# The setup confirms on the first appended bar and stays confirmed for the
# following bars. Prices stay between stop and target, so without dedupe every
# bar would open a new trade for the same setup.
CONFIRM_AND_HOLD_ROWS = [
    ("1.1070", "1.1085", "1.1065", "1.1080"),
    ("1.1080", "1.1090", "1.1075", "1.1085"),
    ("1.1085", "1.1095", "1.1080", "1.1090"),
    ("1.1090", "1.1100", "1.1085", "1.1095"),
]


def test_a_confirmed_setup_opens_at_most_once() -> None:
    result = run_backtest(
        signal_dataset(m5_rows=CONFIRM_AND_HOLD_ROWS), signal_config()
    )
    assert len(result.trades) == 1
    setup_ids = [trade.setup_id for trade in result.trades]
    assert len(set(setup_ids)) == len(setup_ids)


def test_one_trade_per_setup_across_a_run() -> None:
    result = run_backtest(
        signal_dataset(m5_rows=CONFIRM_AND_HOLD_ROWS), signal_config()
    )
    assert len(result.trades) == len({trade.setup_id for trade in result.trades})


def test_step_and_progress_are_deterministic() -> None:
    first_calls: list[tuple[int, int]] = []
    second_calls: list[tuple[int, int]] = []
    first = run_backtest(
        signal_dataset(m5_rows=CONFIRM_AND_HOLD_ROWS),
        signal_config(),
        step=2,
        progress=lambda done, total, _moment: first_calls.append((done, total)),
        progress_every=1,
    )
    second = run_backtest(
        signal_dataset(m5_rows=CONFIRM_AND_HOLD_ROWS),
        signal_config(),
        step=2,
        progress=lambda done, total, _moment: second_calls.append((done, total)),
        progress_every=1,
    )
    assert first.trades == second.trades
    assert first_calls == second_calls
    assert first_calls
    assert first_calls[-1][0] == first_calls[-1][1]


def test_analysis_window_matches_full_history_on_small_fixture() -> None:
    dataset = signal_dataset(m5_rows=CONFIRM_AND_HOLD_ROWS)
    full = run_backtest(dataset, signal_config())
    bounded = run_backtest(dataset, signal_config(), analysis_bars=10000)
    assert full.trades == bounded.trades


def test_tcr_report_schema_is_complete_and_json_safe() -> None:
    result = run_backtest(signal_dataset(m5_rows=WIN_ROWS), signal_config())
    summary = build_tcr_summary(result, days=21)
    for key in (
        "report_type",
        "generated_at",
        "symbols",
        "days",
        "period_start",
        "period_end",
        "initial_balance",
        "final_balance",
        "config_hash",
        "metrics",
        "by_symbol",
        "trades",
        "rejected",
    ):
        assert key in summary
    assert summary["report_type"] == "tcr_backtest"
    assert summary["metrics"]["total_trades"] == 1
    assert summary["by_symbol"]
    assert summary["trades"][0]["symbol"]
    assert summary["trades"][0]["entry_time"]
    assert summary["trades"][0]["exit_time"]
    encoded = json.dumps(summary, sort_keys=True)
    assert '"report_type": "tcr_backtest"' in encoded
