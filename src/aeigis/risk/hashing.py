"""Canonical hashing for risk configuration and decisions (Phase 4).

The risk package is deliberately independent: it must not import from ``smc``,
``decision``, ``mcp`` or any AI-facing module. This small serialization helper
keeps config/decision hashes stable without creating that dependency.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import fields, is_dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Any, Mapping


def to_primitive(value: Any) -> Any:
    if isinstance(value, Enum):
        return to_primitive(value.value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError(f"naive datetime in risk output: {value!r}")
        return value.astimezone(timezone.utc).isoformat()
    if hasattr(value, "model_dump") and callable(value.model_dump):
        return to_primitive(value.model_dump(mode="json"))
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_primitive(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, Mapping):
        return {str(k): to_primitive(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_primitive(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return [to_primitive(v) for v in sorted(value, key=repr)]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    raise TypeError(f"cannot serialize {type(value)!r}")


def canonical_json(value: Any) -> str:
    return json.dumps(
        to_primitive(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    )


def stable_hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()
