"""Deterministic paper-engine replay, records, costs and snapshots (Phase 7)."""
from __future__ import annotations

import inspect
from datetime import timezone
from decimal import Decimal
from pathlib import Path

import pytest

import aeigis.forward.engine as engine_module
from aeigis.contracts.enums import Side, Timeframe, Venue
from aeigis.forward import (
    ENGINE_VERSION,
    ForwardSymbol,
    PaperEngine,
    run_paper_session,
)
from aeigis.risk.engine import evaluate as risk_evaluate
from aeigis.smc.mtf import analyze as smc_analyze
from tests.unit.backtest_fixtures import (
    ENTRY_CLOSE,
    GAP_ROWS,
    LOSS_ROWS,
    WIN_ROWS,
    multi_signal_dataset,
    signal_config,
    signal_dataset,
)

UTC = timezone.utc
SESSION = "fixed"


def _paper(rows, config=None, session_id: str = SESSION):
    return run_paper_session(
        signal_dataset(m5_rows=rows), config or signal_config(), session_id=session_id
    )


# --------------------------------------------------------------------------- #
# Exact deterministic replay of a fixed recorded candle sequence
# --------------------------------------------------------------------------- #
def test_deterministic_win_signal_and_entry_exit() -> None:
    result = _paper(WIN_ROWS)

    assert len(result.signals) == 1
    signal = result.signals[0]
    assert signal.signal_id == f"{SESSION}:{signal.symbol}:{signal.setup_id}"
    assert signal.symbol == "EUR/USD"
    assert signal.venue is Venue.OANDA
    assert signal.side is Side.LONG
    assert signal.setup_timeframe is Timeframe.M15
    assert signal.direction == "BULLISH"
    assert signal.bias == "BULLISH"
    assert signal.entry_price == Decimal("1.1070")
    assert signal.stop_loss == Decimal("1.0990")
    assert signal.take_profit == Decimal("1.12700")
    assert signal.ob_low == Decimal("1.0990")
    assert signal.ob_high == Decimal("1.1060")
    assert signal.reward_multiple == Decimal("2.5")
    assert signal.as_of == ENTRY_CLOSE
    assert signal.proposal_id == f"BT:EUR/USD:{signal.setup_id}"

    assert len(result.decisions) == 1
    decision = result.decisions[0]
    assert decision.approved is True
    assert decision.outcome == "APPROVED"
    assert decision.proposal_id == signal.proposal_id
    assert decision.final_volume == Decimal("0.06")

    assert len(result.trades) == 1
    trade = result.trades[0]
    assert trade.entry_time == ENTRY_CLOSE
    assert trade.entry_price == Decimal("1.1070")
    assert trade.exit_price == Decimal("1.12700")
    assert trade.exit_reason == "TP"
    assert trade.gap_fill is False
    assert trade.volume == Decimal("0.06")
    assert trade.risk_amount == Decimal("48.00")
    assert trade.net_pnl == Decimal("120.000")
    assert trade.r_multiple == 2.5
    assert result.open_trades == ()
    assert result.missed == ()


def test_deterministic_loss_and_gap_exit() -> None:
    loss = _paper(LOSS_ROWS).trades[0]
    assert loss.exit_reason == "SL"
    assert loss.exit_price == Decimal("1.0990")
    assert loss.raw_exit_price == Decimal("1.0990")
    assert loss.gap_fill is False
    assert loss.net_pnl == Decimal("-48.00")
    assert loss.r_multiple == -1.0

    gap = _paper(GAP_ROWS).trades[0]
    assert gap.exit_reason == "SL"
    assert gap.gap_fill is True
    assert gap.raw_exit_price == Decimal("1.0900")
    assert gap.exit_price == Decimal("1.0900")
    assert gap.net_pnl == Decimal("-102.00")
    assert gap.r_multiple == -2.125


def test_costs_are_applied_to_entry_and_exit() -> None:
    base = signal_config()
    execution = base.execution.model_copy(
        update={
            "slippage_per_side": Decimal("0.0001"),
            "spread_overrides": {"EUR/USD": Decimal("0.0002")},
            "commission_overrides": {"EUR/USD": Decimal("5")},
        }
    )
    result = _paper(WIN_ROWS, signal_config(execution=execution))
    trade = result.trades[0]

    assert trade.entry_price == Decimal("1.1072")  # half spread + slippage
    assert trade.exit_price == Decimal("1.12680")
    assert trade.volume == Decimal("0.05")
    assert trade.entry_commission == Decimal("0.25")
    assert trade.exit_commission == Decimal("0.25")
    assert trade.gross_pnl == Decimal("98.000")
    assert trade.net_pnl == Decimal("97.500")
    assert trade.spread_slippage_cost == Decimal("2.00")
    assert trade.r_multiple == pytest.approx(2.2941176470588234)

    free = _paper(WIN_ROWS).trades[0]
    assert trade.net_pnl < free.net_pnl
    assert result.snapshot.total_costs == Decimal("2.50")


# --------------------------------------------------------------------------- #
# Rejected setups / decisions / missed opportunities
# --------------------------------------------------------------------------- #
def test_risk_rejection_records_decision_and_missed_opportunity() -> None:
    result = _paper(WIN_ROWS, signal_config(kill_switch=True))

    assert len(result.signals) == 1
    assert len(result.decisions) == 1
    decision = result.decisions[0]
    assert decision.approved is False
    assert "kill_switch" in decision.failed_checks
    assert decision.reasons

    assert len(result.missed) == 1
    miss = result.missed[0]
    assert miss.reason_code == "REJECTED_BY_RISK"
    assert miss.proposal_id == result.signals[0].proposal_id
    assert miss.decision_id == decision.decision_id
    assert miss.side is Side.LONG
    assert miss.entry_price == Decimal("1.1070")
    assert miss.stop_loss == Decimal("1.0990")
    assert miss.take_profit == Decimal("1.12700")
    assert "kill_switch" in miss.detail

    assert result.trades == ()
    assert result.snapshot.net_pnl == Decimal("0")


def test_concurrency_limit_is_captured_as_missed() -> None:
    result = run_paper_session(
        multi_signal_dataset(("EUR/USD", "GBP/USD", "USD/JPY")),
        signal_config(),
        session_id="multi",
    )
    assert len(result.signals) == 3
    assert {trade.symbol for trade in result.trades} == {"EUR/USD", "GBP/USD"}
    assert len(result.missed) == 1
    miss = result.missed[0]
    assert miss.reason_code == "REJECTED_BY_RISK"
    assert "max_concurrent" in miss.detail
    assert miss.symbol == "USD/JPY"


def test_confirmed_setup_without_proposal_is_recorded_as_missed(monkeypatch) -> None:
    monkeypatch.setattr(engine_module, "build_proposal", lambda *a, **k: None)
    result = _paper(WIN_ROWS)

    assert result.signals == ()
    assert result.trades == ()
    assert len(result.missed) == 1
    miss = result.missed[0]
    assert miss.reason_code == "NO_PROPOSAL"
    assert miss.setup_id is not None
    assert "could not be mapped" in miss.detail


def test_unconfirmed_setup_is_retained_in_evaluations_with_reasons() -> None:
    result = _paper(WIN_ROWS)
    assert result.evaluations

    unconfirmed = [
        record
        for record in result.evaluations
        if record.setup_valid and not record.entry_confirmed
    ]
    assert unconfirmed, "fixture must contain at least one unconfirmed setup"
    first = unconfirmed[0]
    assert first.setup_id is not None
    assert first.reasons  # rejection reason is preserved
    assert first.proposal_id is None
    assert not first.rejection_ok or not first.reached_zone
    assert len(result.signals) == 1  # only the confirmed bar becomes actionable


def test_zero_volume_after_flooring_is_recorded_as_missed() -> None:
    base = signal_config()
    execution = base.execution.model_copy(
        update={"partial_fill_fraction": Decimal("0.000001")}
    )
    result = _paper(WIN_ROWS, signal_config(execution=execution))
    assert result.trades == ()
    assert len(result.signals) == 1
    assert result.decisions[0].approved is True
    assert len(result.missed) == 1
    assert result.missed[0].reason_code == "ZERO_VOLUME"


def test_engine_guards_against_bad_symbols() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    symbol = ForwardSymbol.from_dataset(dataset)[0]

    with pytest.raises(ValueError):
        PaperEngine(signal_config(), ())
    with pytest.raises(ValueError):
        PaperEngine(signal_config(), (symbol, symbol))

    engine = PaperEngine(signal_config(), (symbol,), session_id="guard")
    alien = dataset.symbols[0].m5[0].model_copy(update={"symbol": "NOPE"})
    with pytest.raises(ValueError):
        engine.ingest([alien])


def test_finalize_without_steps_ignores_forming_candles() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    engine = PaperEngine(
        signal_config(),
        ForwardSymbol.from_dataset(dataset),
        session_id="idle",
    )
    item = dataset.symbols[0]
    engine.ingest((*item.h4, *item.m15, *item.m5))
    engine.ingest([item.m5[0].model_copy(update={"is_closed": False})])
    engine.finalize()

    snapshot = engine.snapshot()
    assert snapshot.total_trades == 0
    assert snapshot.open_positions == 0
    assert engine.result().trades == ()


def test_empty_snapshot_and_empty_finalize_are_safe() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    engine = PaperEngine(
        signal_config(),
        ForwardSymbol.from_dataset(dataset),
        session_id="empty",
    )
    empty = engine.snapshot()
    assert empty.total_trades == 0
    assert empty.equity == Decimal("10000")
    engine.finalize()  # no candles yet -> no end time
    engine.ingest_candles(dataset.symbols[0].m5[:2])  # alias for ingest


def test_transient_analysis_error_is_skipped(monkeypatch) -> None:
    calls = {"count": 0}

    def flaky(*args, **kwargs):
        calls["count"] += 1
        if calls["count"] == 1:
            raise ValueError("not enough history")
        return smc_analyze(*args, **kwargs)

    monkeypatch.setattr(engine_module, "analyze", flaky)
    result = _paper(WIN_ROWS)
    assert calls["count"] > 1
    assert len(result.trades) == 1


def test_exhausted_equity_is_recorded_as_missed(monkeypatch) -> None:
    monkeypatch.setattr(
        engine_module, "mark_to_market", lambda *a, **k: Decimal("0")
    )
    result = _paper(WIN_ROWS)
    assert result.trades == ()
    assert len(result.signals) == 1
    assert len(result.decisions) == 0
    assert [miss.reason_code for miss in result.missed] == ["NO_EQUITY"]


# --------------------------------------------------------------------------- #
# Determinism and incremental replay
# --------------------------------------------------------------------------- #
def test_same_candles_produce_identical_results() -> None:
    first = _paper(WIN_ROWS)
    second = _paper(WIN_ROWS)
    assert first == second
    assert first.snapshot == second.snapshot


def test_incremental_feed_matches_one_shot_replay() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    config = signal_config()

    engine = PaperEngine(
        config, ForwardSymbol.from_dataset(dataset), session_id=SESSION
    )
    item = dataset.symbols[0]
    stream = sorted(
        (*item.h4, *item.m15, *item.m5),
        key=lambda candle: (candle.open_time, candle.timeframe.value),
    )
    for start in range(0, len(stream), 7):
        engine.ingest(stream[start : start + 7])
        engine.advance(finalize=False)
    engine.advance(finalize=True, end=dataset.data_end)
    incremental = engine.result()

    one_shot = _paper(WIN_ROWS)
    assert incremental.signals == one_shot.signals
    assert incremental.decisions == one_shot.decisions
    assert incremental.missed == one_shot.missed
    assert incremental.evaluations == one_shot.evaluations
    assert incremental.trades == one_shot.trades
    assert incremental.equity_curve == one_shot.equity_curve
    assert incremental.snapshot == one_shot.snapshot


# --------------------------------------------------------------------------- #
# Continuous performance snapshot
# --------------------------------------------------------------------------- #
def test_snapshot_math_for_win_loss_and_costs() -> None:
    win = _paper(WIN_ROWS).snapshot
    assert win.initial_balance == Decimal("10000")
    assert win.balance == Decimal("10120.000")
    assert win.equity == Decimal("10120.000")
    assert win.realized_pnl == Decimal("120.000")
    assert win.unrealized_pnl == Decimal("0.000")
    assert win.total_trades == 1
    assert (win.wins, win.losses, win.breakeven) == (1, 0, 0)
    assert win.win_rate == 1.0
    assert win.net_pnl == Decimal("120.000")
    assert win.expectancy == Decimal("120.000")
    assert win.avg_r == 2.5
    assert win.max_drawdown == Decimal("0")
    assert win.max_drawdown_pct == 0.0
    assert win.net_return_pct == 1.2
    assert win.total_costs == Decimal("0.00")

    loss = _paper(LOSS_ROWS).snapshot
    assert loss.balance == Decimal("9952.000")
    assert loss.win_rate == 0.0
    assert loss.net_pnl == Decimal("-48.00")
    assert loss.max_drawdown == Decimal("48.00")
    assert loss.max_drawdown_pct == 0.48
    assert loss.net_return_pct == -0.48

    base = signal_config()
    execution = base.execution.model_copy(
        update={
            "slippage_per_side": Decimal("0.0001"),
            "spread_overrides": {"EUR/USD": Decimal("0.0002")},
            "commission_overrides": {"EUR/USD": Decimal("5")},
        }
    )
    costly = _paper(WIN_ROWS, signal_config(execution=execution)).snapshot
    assert costly.net_pnl == Decimal("97.500")
    assert costly.total_costs == Decimal("2.50")
    assert costly.max_drawdown == Decimal("1.25")
    assert costly.max_drawdown_pct == 0.0125
    assert costly.net_return_pct == 0.975


def test_snapshot_updates_continuously_as_session_advances() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    engine = PaperEngine(
        signal_config(), ForwardSymbol.from_dataset(dataset), session_id=SESSION
    )
    item = dataset.symbols[0]

    def slice_until(cutoff):
        return [
            candle
            for candle in (*item.h4, *item.m15, *item.m5)
            if candle.close_time <= cutoff
        ]

    engine.ingest(slice_until(ENTRY_CLOSE))
    engine.advance(finalize=False)
    opened = engine.snapshot()
    assert opened.total_trades == 0
    assert opened.open_positions == 1
    assert opened.balance == Decimal("10000")

    engine.ingest(
        [c for c in (*item.h4, *item.m15, *item.m5) if c.close_time > ENTRY_CLOSE]
    )
    engine.advance(finalize=False)
    closed = engine.snapshot()
    assert closed.total_trades == 1
    assert closed.open_positions == 0
    assert closed.net_pnl == Decimal("120.000")
    assert closed.balance == Decimal("10120.000")


# --------------------------------------------------------------------------- #
# Architecture / paper-only guarantees
# --------------------------------------------------------------------------- #
def test_engine_reuses_production_smc_and_risk() -> None:
    assert engine_module.analyze is smc_analyze
    assert engine_module.evaluate is risk_evaluate


def test_engine_invokes_production_pipeline(monkeypatch) -> None:
    calls = {"analyze": 0, "evaluate": 0}

    def wrapped_analyze(*args, **kwargs):
        calls["analyze"] += 1
        return smc_analyze(*args, **kwargs)

    def wrapped_evaluate(*args, **kwargs):
        calls["evaluate"] += 1
        return risk_evaluate(*args, **kwargs)

    monkeypatch.setattr(engine_module, "analyze", wrapped_analyze)
    monkeypatch.setattr(engine_module, "evaluate", wrapped_evaluate)
    result = _paper(WIN_ROWS)
    assert calls["analyze"] > 0
    assert calls["evaluate"] > 0
    assert len(result.trades) == 1


def test_engine_source_defines_no_smc_or_risk_logic() -> None:
    source = inspect.getsource(engine_module)
    for forbidden in (
        "def detect_swings",
        "def detect_structure",
        "def build_order_blocks",
        "def confirm_setup",
        "def evaluate(",
        "def decide(",
    ):
        assert forbidden not in source


def test_forward_package_has_no_order_submission_path() -> None:
    import aeigis.forward as forward

    package = Path(forward.__file__).parent
    source = "\n".join(
        path.read_text(encoding="utf-8") for path in sorted(package.glob("*.py"))
    )
    for forbidden in (
        "create_order",
        "create_market_order",
        "create_limit_order",
        "place_order",
        "submit_order",
        "cancel_order",
        "fetch_order",
        "fetch_orders",
    ):
        assert forbidden not in source

    result = _paper(WIN_ROWS)
    assert result.metadata["mode"] == "PAPER"
    assert result.metadata["engine_version"] == ENGINE_VERSION
    assert result.config_hash == signal_config().config_hash
