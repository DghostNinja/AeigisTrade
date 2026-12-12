#!/usr/bin/env python3
"""Run a dependency CVE scan and write docs/SECURITY_SCAN.md.

The script prefers pip-audit in the project virtual environment. It never
installs anything itself: if the tool is unavailable it records the blocker,
the exact manual command and exits non-zero without fabricating a clean result.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MARKDOWN = ROOT / "docs" / "SECURITY_SCAN.md"
DEFAULT_JSON = ROOT / "docs" / "SECURITY_SCAN.json"
MANUAL_COMMANDS = (
    "uv pip install --python .venv/bin/python pip-audit",
    ".venv/bin/python -m pip_audit --format json",
    "uvx pip-audit --format json",
)


def _candidate_interpreters() -> list[str]:
    candidates = [sys.executable]
    venv_python = ROOT / ".venv" / "bin" / "python"
    if venv_python.exists():
        resolved = str(venv_python)
        if resolved not in candidates:
            candidates.append(resolved)
    return candidates


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        command,
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=600,
    )


def _is_scan_output(completed: subprocess.CompletedProcess[str]) -> bool:
    text = (completed.stdout or "").strip()
    if not text or text[0] not in "{[":
        return False
    try:
        json.loads(text)
    except json.JSONDecodeError:
        return False
    return completed.returncode in (0, 1)


def _scan_command() -> tuple[Optional[list[str]], str, str]:
    """Return (command, interpreter, reason) for the first working scanner."""
    attempts: list[str] = []
    for interpreter in _candidate_interpreters():
        command = [interpreter, "-m", "pip_audit", "--format", "json"]
        completed = _run(command)
        if _is_scan_output(completed):
            return command, interpreter, "python -m pip_audit"
        attempts.append(
            f"{' '.join(command)} -> {completed.returncode}: "
            f"{(completed.stderr or completed.stdout).strip()[:400]}"
        )
    executable = shutil.which("pip-audit")
    if executable:
        command = [executable, "--format", "json"]
        completed = _run(command)
        if _is_scan_output(completed):
            return command, executable, "pip-audit executable"
        attempts.append(
            f"{' '.join(command)} -> {completed.returncode}: "
            f"{(completed.stderr or completed.stdout).strip()[:400]}"
        )
    return None, sys.executable, "; ".join(attempts) or "pip-audit not found"


def _parse_findings(payload: Any) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    dependencies = payload.get("dependencies", []) if isinstance(payload, dict) else []
    for dependency in dependencies:
        name = dependency.get("name", "?")
        version = dependency.get("version", "?")
        for vulnerability in dependency.get("vulns", []) or []:
            findings.append(
                {
                    "package": name,
                    "version": version,
                    "id": vulnerability.get("id", "?"),
                    "fix_versions": ", ".join(
                        vulnerability.get("fix_versions", []) or []
                    )
                    or "none listed",
                    "aliases": ", ".join(
                        vulnerability.get("aliases", []) or []
                    )
                    or "none",
                    "description": (
                        vulnerability.get("description")
                        or vulnerability.get("summary")
                        or ""
                    ).strip(),
                }
            )
    return findings


def _write_report(
    *,
    markdown_path: Path,
    json_path: Path,
    command: Optional[list[str]],
    interpreter: str,
    method: str,
    findings: list[dict[str, Any]],
    error: str,
) -> None:
    markdown_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    scanned_at = datetime.now(timezone.utc).isoformat()
    if command is not None:
        status = "SCAN COMPLETED"
        summary = (
            f"{len(findings)} finding(s) across the installed dependencies"
            if findings
            else "No known vulnerabilities reported by pip-audit"
        )
    else:
        status = "SCAN BLOCKED"
        summary = "Scanner unavailable; no clean result is claimed"

    lines = [
        "# Dependency CVE Scan",
        "",
        f"- Status: **{status}**",
        f"- Scanned at: `{scanned_at}`",
        f"- Interpreter: `{interpreter}`",
        f"- Method: `{method}`",
        f"- Command: `{' '.join(command) if command else 'not run'}`",
        f"- Summary: {summary}",
        "",
        "## Scope",
        "",
        "The default core install (`requirements.txt`) excludes ccxt and orjson.",
        "CCXT market-data support is an optional extra. Install it with",
        "`pip install -e '.[ccxt]'`; orjson is pulled only by that extra.",
        "",
    ]
    if command is None:
        lines.extend(
            [
                "## Blocker",
                "",
                "pip-audit could not be executed in this environment. This is not a",
                "clean scan. Install it and rerun the command below, or record an",
                "explicit acceptance for the pinned dependency set.",
                "",
                "```text",
                error,
                "```",
                "",
                "## Exact manual commands",
                "",
                "```bash",
                *MANUAL_COMMANDS,
                "```",
                "",
                "Python 3.14 note: pip-audit 2.10.x installs on Python 3.14 in this",
                "repository's virtual environment. If a future release fails to",
                "install, use `uvx pip-audit` or run it under a supported Python",
                "with `--path` pointed at the venv site-packages.",
                "",
            ]
        )
    else:
        lines.extend(
            [
                "## Findings",
                "",
            ]
        )
        if not findings:
            lines.append("No known vulnerabilities were reported.")
            lines.append("")
        else:
            lines.append(
                "| Package | Version | ID | Fix versions | Aliases |"
            )
            lines.append("|---|---|---|---|---|")
            for finding in findings:
                lines.append(
                    "| {package} | {version} | {id} | {fix_versions} | "
                    "{aliases} |".format(**finding)
                )
            lines.append("")
            descriptions = [f for f in findings if f["description"]]
            if descriptions:
                lines.append("## Details")
                lines.append("")
                for finding in descriptions:
                    lines.append(
                        f"- `{finding['package']}=={finding['version']}` "
                        f"`{finding['id']}`: {finding['description']}"
                    )
                lines.append("")

    markdown_path.write_text("\n".join(lines), encoding="utf-8")
    json_path.write_text(
        json.dumps(
            {
                "status": status,
                "scanned_at": scanned_at,
                "interpreter": interpreter,
                "method": method,
                "command": command,
                "findings": findings,
                "error": error,
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markdown", type=Path, default=DEFAULT_MARKDOWN)
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    args = parser.parse_args(argv)

    command, interpreter, method = _scan_command()
    if command is None:
        _write_report(
            markdown_path=args.markdown,
            json_path=args.json,
            command=None,
            interpreter=interpreter,
            method=method,
            findings=[],
            error=method,
        )
        print(f"CVE scan blocked: {method}")
        print("Manual commands:")
        for item in MANUAL_COMMANDS:
            print(f"  {item}")
        return 2

    completed = _run(command)
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        _write_report(
            markdown_path=args.markdown,
            json_path=args.json,
            command=command,
            interpreter=interpreter,
            method=method,
            findings=[],
            error=f"could not parse pip-audit JSON: {exc}",
        )
        return 2

    findings = _parse_findings(payload)
    _write_report(
        markdown_path=args.markdown,
        json_path=args.json,
        command=command,
        interpreter=interpreter,
        method=method,
        findings=findings,
        error="",
    )
    print(
        f"CVE scan complete: {len(findings)} finding(s); report at "
        f"{args.markdown}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
