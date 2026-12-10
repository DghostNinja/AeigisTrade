"""Typed execution-layer failures (Phase 9, P0-3)."""
from __future__ import annotations


class ExecutionError(RuntimeError):
    """Base class for execution failures."""


class DuplicateClientOrderId(ExecutionError):
    """The same client order id was reused for a different order intent."""


class InvalidOrderTransition(ExecutionError):
    """An order state transition is not allowed."""


class OrderNotFound(ExecutionError):
    """No local order exists for the requested client order id."""


class OrderStateTamperedError(ExecutionError):
    """The persisted order row does not match its integrity checksum."""


class BrokerError(ExecutionError):
    """Base class for broker-port failures."""


class BrokerNetworkError(BrokerError):
    """The request may or may not have reached the broker."""


class UnknownOrderError(BrokerError):
    """The broker has no record of the client order id."""


class UnreconciledStateError(ExecutionError):
    """Execution was refused because local and broker state are not reconciled."""
