from __future__ import annotations

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from aeigis.risk import TradeOutcome
from tests.unit.risk_fixtures import make_request

UTC = timezone.utc


@pytest.mark.parametrize(
    "overrides",
    [
        {"symbol": "   "},
        {"entry_price": "0"},
        {"equity": "0"},
        {"balance": "0"},
        {"peak_equity": "0"},
        {"previous_trade_volume": "0"},
        {"stop_loss": "0"},
        {"take_profit": "0"},
        {"free_margin": "-1"},
        {"account_leverage": "-1"},
        {"existing_exposure": "-1"},
        {"spread": "-1"},
        {"commission_per_lot": "-1"},
        {"slippage_per_side": "-1"},
        {"session_time": datetime(2026, 6, 1, 12, 0)},
        {"market_data_time": datetime(2026, 6, 1, 12, 0)},
    ],
)
def test_invalid_requests_are_rejected(overrides) -> None:
    with pytest.raises(ValidationError):
        make_request(**overrides)


def test_trade_outcome_closed_at_must_be_utc_aware() -> None:
    with pytest.raises(ValidationError):
        TradeOutcome(won=False, closed_at=datetime(2026, 6, 1, 12, 0))
    outcome = TradeOutcome(
        won=False, closed_at=datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    )
    assert outcome.closed_at is not None
