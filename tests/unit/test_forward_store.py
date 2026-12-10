"""Forward SQLite journal: schema, lifecycle, idempotency and queries (Phase 7)."""
from __future__ import annotations

from decimal import Decimal

from aeigis.forward import ForwardLog, run_paper_session
from tests.unit.backtest_fixtures import (
    LOSS_ROWS,
    WIN_ROWS,
    make_closed_trade,
    signal_config,
    signal_dataset,
)


def _run(log: ForwardLog, rows, config=None, session_id: str = "sess"):
    return run_paper_session(
        signal_dataset(m5_rows=rows),
        config or signal_config(),
        session_id=session_id,
        log=log,
    )


def test_session_lifecycle_and_record_counts(tmp_path) -> None:
    db = tmp_path / "forward.db"
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    with ForwardLog(str(db)) as log:
        result = _run(log, WIN_ROWS)

        session = log.get_session("sess")
        assert session is not None
        assert session["mode"] == "PAPER"
        assert session["status"] == "COMPLETED"
        assert session["symbols"] == "EUR/USD"
        assert session["initial_balance"] == "10000"
        assert session["engine_version"].startswith("aeigis-forward-paper")
        assert session["data_start"] == dataset.data_start.isoformat()
        assert session["data_end"] == dataset.data_end.isoformat()

        counts = log.counts("sess")
        assert counts == {
            "evaluations": len(result.evaluations),
            "signals": 1,
            "decisions": 1,
            "trades": 1,
            "missed": 0,
            "equity": len(result.equity_curve),
        }
        assert log.counts()["signals"] == 1


def test_signal_decision_trade_and_equity_rows_are_queryable(tmp_path) -> None:
    with ForwardLog(str(tmp_path / "forward.db")) as log:
        result = _run(log, WIN_ROWS)

        signals = log.get_signals("sess")
        assert len(signals) == 1
        assert signals[0]["side"] == "LONG"
        assert signals[0]["venue"] == "OANDA"
        assert signals[0]["entry_price"] == "1.1070"
        assert signals[0]["stop_loss"] == "1.0990"
        assert signals[0]["take_profit"] == "1.12700"
        assert signals[0]["proposal_id"] == result.signals[0].proposal_id

        decisions = log.get_decisions("sess")
        assert len(decisions) == 1
        assert decisions[0]["approved"] == 1
        assert decisions[0]["outcome"] == "APPROVED"
        assert decisions[0]["signal_id"] == result.signals[0].signal_id

        trades = log.get_trades("sess")
        assert len(trades) == 1
        trade = trades[0]
        assert trade["status"] == "CLOSED"
        assert trade["exit_reason"] == "TP"
        assert trade["net_pnl"] == "120.000"
        assert trade["signal_id"] == result.signals[0].signal_id
        assert trade["decision_id"] == result.decisions[0].decision_id
        assert trade["exit_time"] is not None

        equity = log.get_equity("sess")
        assert len(equity) == len(result.equity_curve)
        assert equity[-1]["equity"] == str(result.snapshot.equity)
        assert equity[-1]["open_positions"] == 0

        evaluations = log.get_evaluations("sess")
        assert len(evaluations) == len(result.evaluations)
        assert any(row["entry_confirmed"] == 1 for row in evaluations)


def test_rejection_is_persisted_with_reasons(tmp_path) -> None:
    with ForwardLog(str(tmp_path / "forward.db")) as log:
        result = _run(log, WIN_ROWS, signal_config(kill_switch=True))

        assert result.trades == ()
        decisions = log.get_decisions("sess")
        assert len(decisions) == 1
        assert decisions[0]["approved"] == 0
        assert "kill_switch" in decisions[0]["failed_checks_json"]

        missed = log.get_missed("sess")
        assert len(missed) == 1
        assert missed[0]["reason_code"] == "REJECTED_BY_RISK"
        assert missed[0]["decision_id"] == result.decisions[0].decision_id
        assert missed[0]["entry_price"] == "1.1070"
        assert "kill_switch" in missed[0]["detail"]


def test_rerunning_same_session_is_idempotent(tmp_path) -> None:
    with ForwardLog(str(tmp_path / "forward.db")) as log:
        first = _run(log, WIN_ROWS)
        counts_after_first = log.counts("sess")
        second = _run(log, WIN_ROWS)
        assert log.counts("sess") == counts_after_first
        assert first.trades == second.trades
        assert log.get_session("sess")["status"] == "COMPLETED"


def test_record_exit_inserts_closed_trade_without_prior_entry(tmp_path) -> None:
    with ForwardLog(str(tmp_path / "forward.db")) as log:
        closed = make_closed_trade(net_pnl="75", risk_amount="25")
        log.record_exit("sess", closed)

        rows = log.get_trades("sess")
        assert len(rows) == 1
        row = rows[0]
        assert row["trade_id"] == closed.trade_id
        assert row["status"] == "CLOSED"
        assert row["exit_reason"] == closed.exit_reason
        assert row["net_pnl"] == "75"
        assert row["r_multiple"] == closed.r_multiple
        assert Decimal(row["risk_amount"]) == Decimal("25")


def test_missing_session_returns_none(tmp_path) -> None:
    with ForwardLog(str(tmp_path / "forward.db")) as log:
        assert log.get_session("absent") is None
        assert log.counts("absent") == {
            "evaluations": 0,
            "signals": 0,
            "decisions": 0,
            "trades": 0,
            "missed": 0,
            "equity": 0,
        }


def test_loss_session_is_fully_closed(tmp_path) -> None:
    with ForwardLog(str(tmp_path / "forward.db")) as log:
        _run(log, LOSS_ROWS)
        trades = log.get_trades("sess")
        assert trades[0]["status"] == "CLOSED"
        assert trades[0]["exit_reason"] == "SL"
        assert trades[0]["net_pnl"] == "-48.00"
        assert log.get_session("sess")["status"] == "COMPLETED"
