"""Bridge risk decisions and trade proposals into the approval store.

The risk engine stays the sole approval authority. These helpers only translate
an existing ``TradeProposal`` + ``RiskDecision`` into the approval service's
``TradeProposalInput`` and call ``TradeApprovalService.register`` so the human
approval flow is not re-implemented anywhere.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from aeigis.approval.models import ApprovalRecord, TradeProposalInput
from aeigis.approval.service import TradeApprovalService
from aeigis.backtest.proposals import TradeProposal
from aeigis.modes.models import OperatingMode
from aeigis.risk.models import RiskDecision


def proposal_input_from_trade(
    proposal: TradeProposal,
    *,
    data_reference: str = "",
    strategy_version: str = "",
    config_hash: str = "",
) -> TradeProposalInput:
    """Map an SMC trade proposal to the approval layer's input contract."""
    return TradeProposalInput(
        proposal_id=proposal.proposal_id,
        symbol=proposal.symbol,
        venue=proposal.venue,
        side=proposal.side,
        entry_price=proposal.entry_price,
        stop_loss=proposal.stop_loss,
        take_profit=proposal.take_profit,
        rationale=tuple(proposal.rationale),
        data_reference=data_reference,
        strategy_version=strategy_version,
        config_hash=config_hash,
    )


def record_trade_proposal(
    service: TradeApprovalService,
    proposal: TradeProposal,
    decision: RiskDecision,
    *,
    mode: OperatingMode,
    occurred_at: datetime,
    submitted_by: str = "proposal-engine",
    data_reference: Optional[str] = None,
    strategy_version: Optional[str] = None,
    config_hash: Optional[str] = None,
) -> ApprovalRecord:
    """Record the risk verdict and open the human gate for approved proposals.

    A risk-APPROVED proposal becomes ``PENDING_APPROVAL``. A risk-REJECTED
    proposal is persisted as ``RISK_REJECTED`` and can never be approved by a
    human. Registering the same proposal twice is idempotent.
    """
    proposal_input = proposal_input_from_trade(
        proposal,
        data_reference=(
            data_reference if data_reference is not None else ""
        ),
        strategy_version=(
            strategy_version if strategy_version is not None else ""
        ),
        config_hash=config_hash if config_hash is not None else "",
    )
    return service.register(
        proposal_input,
        decision,
        mode=mode,
        occurred_at=occurred_at,
        submitted_by=submitted_by,
        payload={
            "rationale": list(proposal.rationale),
            "setup_id": proposal.setup_id,
            "setup_timeframe": proposal.setup_timeframe.value,
            "regime": proposal.regime,
            "data_reference": proposal_input.data_reference,
        },
    )
