from __future__ import annotations

import importlib.util

import pytest

from aeigis.smc import (
    OptionalDependencyError,
    analyze,
    build_annotations,
    render_png,
)
from tests.unit.smc_fixtures import AS_OF, SYMBOL, bullish_h4, cfg, m15_bos, m5_confirm


def _bundle():
    return analyze(
        SYMBOL, bullish_h4(), m15_bos(), m5_confirm(), cfg(), as_of=AS_OF
    )


def test_annotation_structures_cover_bos_ob_and_setup() -> None:
    annotations = build_annotations(_bundle())
    assert annotations.symbol == SYMBOL
    assert any(zone.kind == "ORDER_BLOCK" for zone in annotations.zones)
    kinds = {marker.kind for marker in annotations.markers}
    assert "BOS" in kinds
    assert "SETUP" in kinds
    assert "EQUILIBRIUM" in kinds


def test_matplotlib_rendering_is_optional_and_guarded(tmp_path) -> None:
    annotations = build_annotations(_bundle())
    output = tmp_path / "chart.png"
    if importlib.util.find_spec("matplotlib") is None:
        with pytest.raises(OptionalDependencyError):
            render_png(annotations, m15_bos(), output)
    else:  # pragma: no cover - only when matplotlib is explicitly installed
        assert render_png(annotations, m15_bos(), output) == str(output)
        assert output.exists()
