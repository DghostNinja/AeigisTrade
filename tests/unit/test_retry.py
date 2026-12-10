"""Unit tests for the shared jittered-backoff helper."""
from __future__ import annotations

import requests

from aeigis.adapters.errors import (
    DataUnavailableError,
    RateLimitError,
    VenueRequestError,
)
from aeigis.adapters.retry import with_retries


class TestWithRetries:
    def test_success_first_try(self):
        sleeps: list[float] = []
        result = with_retries(lambda: 42, max_retries=3, sleep=sleeps.append)
        assert result == 42
        assert sleeps == []

    def test_retries_transient_then_succeeds(self):
        attempts = {"n": 0}
        sleeps: list[float] = []

        def flaky():
            attempts["n"] += 1
            if attempts["n"] < 3:
                raise VenueRequestError("boom", status_code=503)
            return "ok"

        result = with_retries(
            flaky, max_retries=3, sleep=sleeps.append, rng=lambda: 0.0, base_delay=0.1
        )
        assert result == "ok"
        assert attempts["n"] == 3
        assert len(sleeps) == 2
        # exponential: 0.1*2^0*(1+0), 0.1*2^1*(1+0)
        assert sleeps[0] == 0.1
        assert sleeps[1] == 0.2

    def test_non_retryable_raises_immediately(self):
        attempts = {"n": 0}

        def bad():
            attempts["n"] += 1
            raise VenueRequestError("nope", status_code=400)

        try:
            with_retries(bad, max_retries=5, sleep=lambda _s: None)
        except VenueRequestError:
            pass
        else:
            raise AssertionError("expected VenueRequestError")
        assert attempts["n"] == 1

    def test_exhausted_5xx_raises_venue_error(self):
        def always():
            raise VenueRequestError("down", status_code=500)

        try:
            with_retries(always, max_retries=2, sleep=lambda _s: None)
        except VenueRequestError as exc:
            assert exc.status_code == 500
        else:
            raise AssertionError("expected VenueRequestError")

    def test_exhausted_429_raises_rate_limit(self):
        def limited():
            raise VenueRequestError("limited", status_code=429)

        try:
            with_retries(limited, max_retries=1, sleep=lambda _s: None)
        except RateLimitError:
            pass
        else:
            raise AssertionError("expected RateLimitError")

    def test_transport_errors_exhaust_to_data_unavailable(self):
        def down():
            raise requests.ConnectionError("net down")

        try:
            with_retries(down, max_retries=1, sleep=lambda _s: None)
        except DataUnavailableError as exc:
            assert "network failure" in str(exc)
        else:
            raise AssertionError("expected DataUnavailableError")

    def test_builtin_connection_error_retried(self):
        attempts = {"n": 0}

        def flaky():
            attempts["n"] += 1
            if attempts["n"] == 1:
                raise ConnectionError("reset")
            return "recovered"

        assert (
            with_retries(flaky, max_retries=2, sleep=lambda _s: None) == "recovered"
        )
