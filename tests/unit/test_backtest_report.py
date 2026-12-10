from __future__ import annotations

import hashlib
import json

from aeigis.backtest import (
    build_report,
    render_markdown,
    report_json,
    run_backtest,
    write_report,
)
from tests.unit.backtest_fixtures import WIN_ROWS, signal_config, signal_dataset


def _report():
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    result = run_backtest(dataset, signal_config())
    return result, dataset


def test_report_embeds_reproducibility_metadata() -> None:
    result, dataset = _report()
    report = build_report(
        result,
        dataset,
        code_version="0.5.0-test",
        git_commit="deadbeef",
    )
    metadata = report["metadata"]
    assert metadata["code_version"] == "0.5.0-test"
    assert metadata["git_commit"] == "deadbeef"
    assert metadata["config_hash"] == result.config_hash
    assert metadata["smc_config_hash"]
    assert metadata["risk_config_hash"]
    assert metadata["dataset_ref"] == dataset.dataset_ref
    assert metadata["data_period"]["start"] == dataset.data_start.isoformat()
    assert metadata["data_period"]["end"] == dataset.data_end.isoformat()
    assert metadata["costs_included"] is True


def test_report_contains_all_required_sections_and_no_images() -> None:
    result, dataset = _report()
    report = build_report(
        result, dataset, code_version="0.5.0-test", git_commit="deadbeef"
    )
    markdown = render_markdown(report)
    for expected in (
        "# Aeigis Backtest Report",
        "## Reproducibility",
        "## Headline metrics",
        "## Baseline comparison",
        "## Breakdowns",
        "### By symbol",
        "### By timeframe",
        "### By session",
        "### By regime",
        "### Long vs short",
        "## Rejected proposals",
        "## Trades",
        "Profit factor",
        "Max drawdown",
        "Sharpe",
        "Sortino",
        "Recovery factor",
    ):
        assert expected in markdown
    assert ".png" not in markdown
    assert "![" not in markdown


def test_report_json_is_deterministic() -> None:
    result, dataset = _report()
    first = build_report(
        result, dataset, code_version="0.5.0-test", git_commit="deadbeef"
    )
    second = build_report(
        result, dataset, code_version="0.5.0-test", git_commit="deadbeef"
    )
    assert report_json(first) == report_json(second)
    parsed = json.loads(report_json(first))
    assert parsed["metadata"]["config_hash"] == result.config_hash
    assert parsed["metrics"]["total_trades"] == 1
    assert len(parsed["trades"]) == 1


def test_write_report_creates_json_and_markdown(tmp_path) -> None:
    result, dataset = _report()
    report = build_report(
        result, dataset, code_version="0.5.0-test", git_commit="deadbeef"
    )
    json_path, markdown_path = write_report(
        report, tmp_path / "report.json", tmp_path / "report.md"
    )
    assert json_path.exists() and markdown_path.exists()
    assert json.loads(json_path.read_text())["metadata"]["git_commit"] == "deadbeef"
    assert markdown_path.read_text().startswith("# Aeigis Backtest Report")


def test_rejected_proposals_appear_in_report() -> None:
    dataset = signal_dataset(m5_rows=WIN_ROWS)
    result = run_backtest(dataset, signal_config(kill_switch=True))
    report = build_report(
        result, dataset, code_version="0.5.0-test", git_commit="deadbeef"
    )
    assert len(report["rejected"]) == 1
    assert "kill_switch" in report["rejected"][0]["failed_checks"]
    markdown = render_markdown(report)
    assert "kill_switch" in markdown


def test_report_matches_golden_hash() -> None:
    result, dataset = _report()
    report = build_report(
        result, dataset, code_version="0.5.0-test", git_commit="deadbeef"
    )
    digest = hashlib.sha256(report_json(report).encode("utf-8")).hexdigest()
    assert digest == "8371bb059c2d5676e7317eeaa530f5a89d3ddfd10fcfa45270bf8c6428a49212"
