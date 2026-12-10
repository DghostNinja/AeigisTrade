from __future__ import annotations

import pytest
from pydantic import ValidationError

from aeigis.contracts.enums import Timeframe
from aeigis.smc import SMCConfig, canonical_json, stable_hash
from tests.unit.smc_fixtures import cfg


def test_config_hash_is_deterministic_and_frozen() -> None:
    first = cfg()
    second = cfg()
    assert first.config_hash == second.config_hash
    assert len(first.config_hash) == 64

    with pytest.raises(ValidationError):
        first.swing_lookback = 5


def test_config_hash_changes_with_any_parameter() -> None:
    base = cfg()
    assert cfg(swing_lookback=2).config_hash != base.config_hash
    assert cfg(displacement_threshold=2.0).config_hash != base.config_hash
    assert cfg(ob_definition="BODY").config_hash != base.config_hash


def test_config_validates_parameters_and_timeframes() -> None:
    with pytest.raises(ValidationError):
        SMCConfig(swing_lookback=0)
    with pytest.raises(ValidationError):
        SMCConfig(
            bias_timeframe=Timeframe.H4,
            setup_timeframe=Timeframe.H4,
            entry_timeframe=Timeframe.M5,
        )
    assert cfg().timeframes == (Timeframe.H4, Timeframe.M15, Timeframe.M5)


def test_canonical_serialization_detects_unsupported_types() -> None:
    assert stable_hash({"b": 1, "a": [1, 2]}) == stable_hash({"a": [1, 2], "b": 1})
    assert canonical_json({"a": 1}) == '{"a":1}'
    with pytest.raises(TypeError):
        canonical_json(object())
