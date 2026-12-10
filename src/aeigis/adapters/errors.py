"""Typed adapter errors. Never include credentials in messages (spec §8)."""
from __future__ import annotations


class AdapterError(Exception):
    """Base class for venue connectivity/normalization errors."""


class DataUnavailableError(AdapterError):
    """Venue returned no usable data after retries (raise, never silently drop)."""


class VenueRequestError(AdapterError):
    """Venue returned a non-success HTTP/transport error."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class AdapterAuthError(AdapterError):
    """Authentication/authorization rejected by the venue (bad/expired token)."""


class RateLimitError(AdapterError):
    """Venue rate limit hit and retries were exhausted."""


class DataValidationError(Exception):
    """Normalized data failed validation; fails safely (spec §14.12)."""

    def __init__(self, message: str, issues: list | None = None) -> None:
        super().__init__(message)
        self.issues = issues or []
