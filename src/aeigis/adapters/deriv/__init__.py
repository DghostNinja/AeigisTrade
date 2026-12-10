"""Deriv adapter package (new API, D4)."""

from aeigis.adapters.deriv.adapter import DerivAdapter
from aeigis.adapters.deriv.broker import DerivBroker
from aeigis.adapters.deriv.client import (
    DEFAULT_PUBLIC_WS_URL,
    DEFAULT_REST_URL,
    DerivApiError,
    DerivRestClient,
    DerivWebSocketClient,
)
from aeigis.adapters.deriv.symbols import (
    base_quote,
    from_deriv_symbol,
    to_deriv_symbol,
)

__all__ = [
    "DEFAULT_PUBLIC_WS_URL",
    "DEFAULT_REST_URL",
    "DerivAdapter",
    "DerivApiError",
    "DerivBroker",
    "DerivRestClient",
    "DerivWebSocketClient",
    "base_quote",
    "from_deriv_symbol",
    "to_deriv_symbol",
]
