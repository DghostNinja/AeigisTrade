from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal

import pytest

from aeigis.contracts.enums import Side
from aeigis.risk import canonical_json, stable_hash
from aeigis.risk.hashing import to_primitive

UTC = timezone.utc


@dataclass
class _Point:
    x: int


def test_to_primitive_covers_supported_types() -> None:
    assert to_primitive(Side.LONG) == "LONG"
    assert to_primitive(Decimal("1.50")) == "1.50"
    assert to_primitive(_Point(1)) == {"x": 1}
    assert to_primitive({"b": 1, "a": (1, 2)}) == {"b": 1, "a": [1, 2]}
    assert to_primitive(frozenset({2, 1})) == [1, 2]
    assert to_primitive(None) is None
    assert to_primitive("x") == "x"
    assert to_primitive(1.5) == 1.5
    assert to_primitive(True) is True


def test_to_primitive_normalizes_aware_datetime() -> None:
    moment = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    assert to_primitive(moment) == "2026-06-01T12:00:00+00:00"


def test_to_primitive_rejects_naive_datetime_and_unknown_types() -> None:
    with pytest.raises(ValueError):
        to_primitive(datetime(2026, 6, 1, 12, 0))
    with pytest.raises(TypeError):
        to_primitive(object())


def test_canonical_json_is_key_order_independent() -> None:
    assert canonical_json({"b": 1, "a": [1, 2]}) == canonical_json(
        {"a": [1, 2], "b": 1}
    )
    assert stable_hash({"b": 1, "a": [1, 2]}) == stable_hash(
        {"a": [1, 2], "b": 1}
    )
    assert canonical_json({"a": 1}) == '{"a":1}'
