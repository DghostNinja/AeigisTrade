"""Validate the Phase 6 Hermes skill definitions."""
from __future__ import annotations

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SKILLS_DIR = REPO_ROOT / "hermes-skills"

EXPECTED_SKILLS = {
    "smc-market-structure",
    "smc-order-blocks",
    "smc-mtf-analysis",
    "smc-entry-execution",
    "trading-risk-manager",
    "trading-backtesting",
    "trading-forward-testing",
    "trading-journal",
    "trading-performance-review",
}

UNBUILT_SKILLS = {"trading-forward-testing", "trading-journal"}


def _read_skill(name: str) -> tuple[dict[str, str], str]:
    text = (SKILLS_DIR / name / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n"), f"{name}: missing frontmatter"
    end = text.index("\n---\n", 4)
    raw_frontmatter = text[4:end]
    body = text[end + len("\n---\n") :]
    frontmatter: dict[str, str] = {}
    for line in raw_frontmatter.splitlines():
        if not line.strip():
            continue
        key, separator, value = line.partition(":")
        assert separator, f"{name}: invalid frontmatter line {line!r}"
        frontmatter[key.strip()] = value.strip()
    return frontmatter, body


def test_all_nine_skills_exist_with_valid_frontmatter() -> None:
    found = {
        path.parent.name
        for path in SKILLS_DIR.glob("*/SKILL.md")
    }
    assert found == EXPECTED_SKILLS

    for name in sorted(EXPECTED_SKILLS):
        frontmatter, body = _read_skill(name)
        assert frontmatter.get("name") == name
        description = frontmatter.get("description", "")
        assert description, f"{name}: missing description"
        assert len(description) <= 60, f"{name}: description too long"
        assert description.endswith("."), f"{name}: description needs a period"
        assert "## When to use" in body
        assert "## MCP tools" in body
        assert "## Risk rule" in body
        assert "deterministic" in body.lower()
        assert "never bypass" in body.lower()


def test_skills_reference_only_real_or_future_marked_tools() -> None:
    real_tools = {
        "market_data_get",
        "smc_analyze",
        "risk_evaluate",
        "backtest_run",
    }
    for name in sorted(EXPECTED_SKILLS):
        _, body = _read_skill(name)
        for tool in real_tools:
            if tool in body:
                assert f"`{tool}`" in body
        assert "approve_proposal" not in body
        assert "execute_trade" not in body


def test_unbuilt_capabilities_are_marked_todo_without_fabrication() -> None:
    for name in sorted(UNBUILT_SKILLS):
        _, body = _read_skill(name)
        assert "TODO" in body, f"{name}: unbuilt capability must be TODO"
        assert "not built" in body.lower()
        assert "do not" in body.lower()
