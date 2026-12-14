"""The explainer must read playbook times correctly.

`aeigis.explain` is the tool used to answer "why did the engine miss the setup I
saw". A wrong local-to-UTC conversion would blame the wrong gate, so the parsing
and symbol handling are pinned here.
"""
from __future__ import annotations

from datetime import datetime, timezone

import pytest

from aeigis.explain import _parse_moment, _symbol_code


def test_wat_time_is_converted_to_utc() -> None:
    moment = _parse_moment("2026-12-12 09:30", 60)
    assert moment == datetime(2026, 12, 12, 8, 30, tzinfo=timezone.utc)


def test_iso_style_input_is_accepted() -> None:
    moment = _parse_moment("2026-12-12T13:00", 60)
    assert moment == datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)


def test_date_only_means_midnight_local() -> None:
    moment = _parse_moment("2026-12-12", 60)
    assert moment == datetime(2026, 12, 11, 23, 0, tzinfo=timezone.utc)


def test_garbage_is_rejected() -> None:
    with pytest.raises(ValueError):
        _parse_moment("yesterday morning", 60)


def test_display_symbol_and_deriv_code_both_work() -> None:
    assert _symbol_code("frxGBPUSD") == "frxGBPUSD"
    assert _symbol_code("GBP/USD") == "frxGBPUSD"
