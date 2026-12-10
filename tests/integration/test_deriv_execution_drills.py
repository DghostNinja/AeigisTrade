"""Opt-in Deriv DEMO execution drills (default OFF).

Enable with ``DERIV_EXECUTION_DRILLS=true``. The broker only resolves demo
accounts; the drill submits the smallest allowed crypto multiplier contract
(stake 1) and immediately cancels/sells it back, then reconciles. It must
never be pointed at a real account.
"""
from __future__ import annotations

import uuid

import pytest

from aeigis.adapters.deriv import DerivBroker
from aeigis.adapters.errors import DataUnavailableError
from aeigis.config.settings import load_settings
from aeigis.contracts.enums import Side, Venue
from aeigis.contracts.timestamps import now_utc
from aeigis.execution import (
    ExecutionService,
    OrderIntent,
    OrderState,
    OrderStore,
)

pytestmark = [pytest.mark.deriv, pytest.mark.integration]

SETTINGS = load_settings()
ENABLED = SETTINGS.deriv_execution_drills
requires_drill = pytest.mark.skipif(
    not ENABLED,
    reason="DERIV_EXECUTION_DRILLS is not true - skipping demo execution drill",
)
requires_credentials = pytest.mark.skipif(
    not SETTINGS.deriv_configured,
    reason="DERIV_API_TOKEN/DERIV_APP_ID not set",
)
requires_demo = pytest.mark.skipif(
    not SETTINGS.deriv_demo,
    reason="DERIV_DEMO is not true - refusing to drill on a real account",
)


@requires_drill
@requires_credentials
@requires_demo
def test_demo_submit_cancel_and_reconcile_tiny_contract():
    broker = DerivBroker(
        SETTINGS.deriv_api_token or "",
        SETTINGS.deriv_app_id or "",
        account_id=SETTINGS.deriv_account_id,
        demo=True,
        allow_live=False,
        rest_url=SETTINGS.deriv_rest_url,
        public_ws_url=SETTINGS.deriv_public_ws_url,
        timeout=SETTINGS.http_timeout_seconds,
        max_retries=SETTINGS.max_retries,
    )
    assert broker.is_demo is True, "drill resolved a non-demo account"

    try:
        reference = broker.get_ticker("BTC/USD").last
    except DataUnavailableError:
        pytest.skip("Deriv market data unavailable for drill reference")
    reference = reference or 0

    store = OrderStore(":memory:")
    service = ExecutionService(store, broker)
    intent = OrderIntent(
        proposal_id=f"deriv-drill-{uuid.uuid4().hex}",
        symbol="BTC/USD",
        venue=Venue.DERIV,
        side=Side.LONG,
        volume=1,  # minimum stake, demo only
        reference_price=reference,
    )

    record = None
    try:
        record = service.submit(intent, occurred_at=now_utc())
        assert record.state is OrderState.SUBMITTED
        assert record.filled_volume == 1
    finally:
        if record is not None and not record.state.terminal:
            canceled = service.cancel(
                record.client_order_id, occurred_at=now_utc()
            )
            assert canceled.state is OrderState.CANCELED

    result = service.reconcile(occurred_at=now_utc())
    assert result.reconciled is True, [
        drift.model_dump() for drift in result.drifts
    ]
