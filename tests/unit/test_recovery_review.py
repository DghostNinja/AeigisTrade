"""Restart, persistence and reproducible re-run tests added by the Phase 8 review.

These exercise the recovery properties that the current code actually supports:
SQLite state survives a process restart, re-ingesting/rerunning is idempotent,
and the deterministic backtest/paper paths reproduce identical results from a
fresh engine instance.
"""
from __future__ import annotations

import json

from aeigis.backtest import build_report, run_backtest
from aeigis.contracts.enums import Timeframe
from aeigis.data.store import MarketDataStore
from aeigis.forward import ForwardLog, run_paper_session
from tests.unit.backtest_fixtures import WIN_ROWS, signal_config, signal_dataset


def test_market_data_store_survives_restart_and_reingest_is_idempotent(
    tmp_path, closed_series
) -> None:
    db = tmp_path / "market.db"

    with MarketDataStore(str(db)) as store:
        store.upsert_candles(closed_series)
        assert store.count_candles("EUR/USD", Timeframe.M15) == 10

    with MarketDataStore(str(db)) as reopened:
        assert reopened.count_candles("EUR/USD", Timeframe.M15) == 10
        read_back = reopened.get_candles("EUR/USD", Timeframe.M15)
        assert [c.open_time for c in read_back] == [c.open_time for c in closed_series]
        assert [c.close for c in read_back] == [c.close for c in closed_series]

        reopened.upsert_candles(closed_series)
        assert reopened.count_candles("EUR/USD", Timeframe.M15) == 10


def test_forward_log_survives_restart_and_rerun_is_idempotent(tmp_path) -> None:
    db = tmp_path / "forward.db"
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    config = signal_config()

    with ForwardLog(str(db)) as log:
        first = run_paper_session(
            dataset, config, session_id="restart-session", log=log
        )
        counts_after_first = log.counts("restart-session")
        assert counts_after_first["trades"] == 1
        assert log.get_session("restart-session")["status"] == "COMPLETED"

    with ForwardLog(str(db)) as reopened:
        session = reopened.get_session("restart-session")
        assert session is not None
        assert session["status"] == "COMPLETED"
        assert reopened.counts("restart-session") == counts_after_first

        second = run_paper_session(
            dataset, config, session_id="restart-session", log=reopened
        )
        assert reopened.counts("restart-session") == counts_after_first
        assert first.trades == second.trades
        assert first.snapshot == second.snapshot
        assert first.config_hash == second.config_hash


def test_backtest_rerun_from_scratch_is_reproducible() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    config = signal_config()

    first = build_report(
        run_backtest(dataset, config),
        dataset,
        code_version="review-test",
        git_commit="deadbeef",
    )
    second = build_report(
        run_backtest(dataset, config),
        dataset,
        code_version="review-test",
        git_commit="deadbeef",
    )

    assert json.dumps(first, sort_keys=True) == json.dumps(second, sort_keys=True)
    assert first["metadata"]["config_hash"] == second["metadata"]["config_hash"]
    assert first["metrics"] == second["metrics"]
