"""Deterministic client-order-id derivation (Phase 9, P0-3)."""
from __future__ import annotations

from decimal import Decimal
from typing import Optional

from aeigis.contracts.enums import OrderType, Side, Venue
from aeigis.execution.models import OrderIntent
from aeigis.risk.hashing import stable_hash


def make_client_order_id(
    intent: OrderIntent,
) -> str:
    """Derive a stable idempotency key from a trade intent.

    The same intent always maps to the same client id, so a retry after a crash
    or a network error can never double-submit. A distinct proposal id yields a
    distinct key for otherwise identical order parameters.
    """
    payload = {
        "proposal_id": intent.proposal_id,
        "symbol": intent.symbol,
        "venue": intent.venue.value,
        "side": intent.side.value,
        "order_type": intent.order_type.value,
        "volume": str(intent.volume),
        "price": None if intent.price is None else str(intent.price),
        "stop_loss": None if intent.stop_loss is None else str(intent.stop_loss),
        "take_profit": (
            None if intent.take_profit is None else str(intent.take_profit)
        ),
        "risk_input_hash": intent.risk_input_hash,
    }
    return "aeigis-" + stable_hash(payload)[:32]


def make_client_order_id_from_fields(
    *,
    proposal_id: str,
    symbol: str,
    venue: Venue,
    side: Side,
    order_type: OrderType,
    volume: Decimal,
    price: Optional[Decimal] = None,
    stop_loss: Optional[Decimal] = None,
    take_profit: Optional[Decimal] = None,
    risk_input_hash: Optional[str] = None,
) -> str:
    return make_client_order_id(
        OrderIntent(
            proposal_id=proposal_id,
            symbol=symbol,
            venue=venue,
            side=side,
            order_type=order_type,
            volume=volume,
            price=price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            risk_input_hash=risk_input_hash,
        )
    )
