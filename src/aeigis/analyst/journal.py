"""Append delivered analyst plans to the existing forward paper journal.

Each plan is written as a confirmed ``SignalRecord`` only. No entry, exit or
order is created, so the record proves the plan was generated but never claims
it was executed.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from aeigis.backtest.config import BacktestConfig
from aeigis.forward.models import SignalRecord
from aeigis.forward.store import ForwardLog


class AnalystJournal:
    def __init__(
        self,
        db_path: str | Path,
        *,
        logger: Optional[logging.Logger] = None,
    ) -> None:
        self.db_path = str(db_path)
        self._logger = logger or logging.getLogger(__name__)

    def record_plan(
        self,
        plan,
        *,
        session_id: Optional[str] = None,
    ) -> bool:
        """Persist the plan as a paper signal; return True on success."""
        config = plan.backtest_config
        if config is None:
            config = BacktestConfig(initial_balance=plan.account_balance)
        resolved_session = session_id or f"analyst-paper:{plan.symbol}"
        signal = SignalRecord(
            signal_id=f"{resolved_session}:{plan.setup_id}",
            as_of=plan.as_of,
            symbol=plan.symbol,
            venue=plan.venue,
            side=plan.side,
            setup_id=plan.setup_id,
            setup_timeframe=plan.setup_timeframe,
            direction=plan.direction.value,
            bias=plan.h4_bias.value,
            entry_price=plan.entry,
            stop_loss=plan.stop_loss,
            take_profit=plan.take_profit,
            ob_low=plan.ob_low,
            ob_high=plan.ob_high,
            reward_multiple=plan.reward_multiple,
            rationale=(plan.reason, plan.news_note),
            proposal_id=plan.proposal_id,
        )
        try:
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
            with ForwardLog(self.db_path) as log:
                log.start_session(
                    session_id=resolved_session,
                    mode="PAPER",
                    config=config,
                    symbols=(plan.symbol,),
                    data_start=plan.as_of,
                    data_end=plan.as_of,
                    created_at=plan.as_of,
                )
                log.record_signal(resolved_session, signal)
        except Exception as exc:  # noqa: BLE001 - journaling must not crash alerts
            self._logger.warning(
                "analyst journal write failed (%s)", type(exc).__name__
            )
            return False
        return True
