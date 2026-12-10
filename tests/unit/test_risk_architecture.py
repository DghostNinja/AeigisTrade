from __future__ import annotations

from pathlib import Path

RISK_DIR = Path(__file__).resolve().parents[2] / "src" / "aeigis" / "risk"

FORBIDDEN = (
    "aeigis.smc",
    "aeigis.decision",
    "aeigis.mcp",
    "aeigis.adapters",
    "aeigis.backtest",
    "aeigis.forwardtest",
    "aeigis.journal",
    "import random",
    "from random",
    "datetime.now",
    "time.time",
)


def test_risk_package_has_no_upward_or_nondeterministic_dependencies() -> None:
    offenders: list[str] = []
    for path in sorted(RISK_DIR.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for token in FORBIDDEN:
            if token in text:
                offenders.append(f"{path.name}: {token}")
    assert offenders == []


def test_risk_imports_do_not_load_smc() -> None:
    import subprocess
    import sys

    script = """
import sys
import aeigis.risk
assert not any(
    name == "aeigis.smc" or name.startswith("aeigis.smc.")
    for name in sys.modules
)
"""
    subprocess.run(
        [sys.executable, "-c", script],
        check=True,
        capture_output=True,
        text=True,
    )
