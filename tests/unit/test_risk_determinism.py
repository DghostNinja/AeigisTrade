from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from aeigis.risk import canonical_json, decide, evaluate, stable_hash
from tests.unit.risk_fixtures import make_config, make_request

GOLDEN = Path(__file__).resolve().parents[1] / "fixtures" / "risk" / "golden_decision.json"
SCRIPT = """
from tests.unit.risk_fixtures import make_request
from aeigis.risk import evaluate, stable_hash
print(stable_hash(evaluate(make_request())))
"""


def _decision():
    return evaluate(make_request())


def test_identical_inputs_and_config_are_byte_identical() -> None:
    first = _decision()
    second = _decision()
    assert canonical_json(first) == canonical_json(second)
    assert stable_hash(first) == stable_hash(second)
    assert first.config_hash == second.config_hash
    assert first.input_hash == second.input_hash


def test_decide_is_an_alias_of_evaluate() -> None:
    assert canonical_json(decide(make_request())) == canonical_json(evaluate(make_request()))


def test_golden_decision() -> None:
    assert GOLDEN.exists(), f"missing golden fixture: {GOLDEN}"
    assert canonical_json(_decision()) == GOLDEN.read_text(encoding="utf-8")


def test_decision_hash_is_stable_across_processes() -> None:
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
    assert results[0] == stable_hash(_decision())


def test_changing_config_changes_decision_hash() -> None:
    base = _decision()
    changed = evaluate(make_request(), make_config(min_rr="3"))
    assert base.config_hash != changed.config_hash
    assert stable_hash(base) != stable_hash(changed)


def test_changing_input_changes_input_hash() -> None:
    base = _decision()
    changed = evaluate(make_request(equity="20000"))
    assert base.input_hash != changed.input_hash
    assert base.config_hash == changed.config_hash
