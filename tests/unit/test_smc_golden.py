from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from aeigis.smc import analyze, canonical_json, stable_hash
from tests.unit.smc_fixtures import (
    AS_OF,
    SYMBOL,
    bullish_h4,
    cfg,
    m15_bos,
    m5_confirm,
)

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "smc" / "golden_bundle.json"
SCRIPT = """
from tests.unit.smc_fixtures import AS_OF, SYMBOL, bullish_h4, cfg, m15_bos, m5_confirm
from aeigis.smc import analyze, stable_hash
bundle = analyze(SYMBOL, bullish_h4(), m15_bos(), m5_confirm(), cfg(), as_of=AS_OF)
print(stable_hash(bundle))
"""


def _bundle(config=None):
    return analyze(
        SYMBOL,
        bullish_h4(),
        m15_bos(),
        m5_confirm(),
        config or cfg(),
        as_of=AS_OF,
    )


def test_identical_input_and_config_are_byte_identical() -> None:
    first = _bundle()
    second = _bundle()
    assert canonical_json(first) == canonical_json(second)
    assert stable_hash(first) == stable_hash(second)
    assert first.config_hash == second.config_hash


def test_golden_serialized_bundle() -> None:
    assert GOLDEN.exists(), f"missing golden fixture: {GOLDEN}"
    assert canonical_json(_bundle()) == GOLDEN.read_text(encoding="utf-8")


def test_bundle_hash_is_stable_across_processes() -> None:
    results = []
    for _ in range(2):
        completed = subprocess.run(
            [sys.executable, "-c", SCRIPT],
            capture_output=True,
            text=True,
            check=True,
        )
        results.append(completed.stdout.strip())
    assert results[0] == results[1]
    assert results[0] == stable_hash(_bundle())


def test_changing_config_changes_the_hash() -> None:
    base = _bundle()
    changed = _bundle(cfg(swing_lookback=2))
    assert base.config_hash != changed.config_hash
    assert stable_hash(base) != stable_hash(changed)
