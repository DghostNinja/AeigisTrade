"""Shared retry helper: jittered exponential backoff for venue calls.

Network failures and transient venue errors (429/5xx) are retried; auth and
other 4xx errors fail fast. Never logs or stores credentials.
"""
from __future__ import annotations

import random
import time
from typing import Callable, TypeVar

import requests

from aeigis.adapters.errors import (
    DataUnavailableError,
    RateLimitError,
    VenueRequestError,
)

T = TypeVar("T")

_RETRYABLE_STATUS = (429, 500, 502, 503, 504)


def with_retries(
    fn: Callable[[], T],
    *,
    max_retries: int = 3,
    base_delay: float = 0.5,
    sleep: Callable[[float], None] | None = None,
    rng: Callable[[], float] | None = None,
    what: str = "request",
) -> T:
    """Run `fn`, retrying transient failures with jittered exponential backoff.

    `sleep`/`rng` default to time.sleep/random.random resolved at call time so
    tests can patch them.
    """
    sleep_fn = sleep if sleep is not None else time.sleep
    rng_fn = rng if rng is not None else random.random
    attempt = 0
    while True:
        try:
            return fn()
        except VenueRequestError as exc:
            retryable = exc.status_code in _RETRYABLE_STATUS
            if not retryable or attempt >= max_retries:
                if exc.status_code == 429 and attempt >= max_retries:
                    raise RateLimitError(
                        f"rate limited on {what} after {attempt} retries"
                    ) from exc
                raise
        except (requests.ConnectionError, requests.Timeout, ConnectionError):
            if attempt >= max_retries:
                raise DataUnavailableError(
                    f"network failure on {what} after {attempt} retries"
                ) from None

        delay = base_delay * (2**attempt) * (1.0 + rng_fn())
        sleep_fn(delay)
        attempt += 1
