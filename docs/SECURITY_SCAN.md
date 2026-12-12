# Dependency CVE Scan

- Status: **SCAN COMPLETED**
- Scanned at: `2026-12-12T07:40:03.738251+00:00`
- Interpreter: `/home/ghost/Test/AeigisTrade/.venv/bin/python`
- Method: `python -m pip_audit`
- Command: `/home/ghost/Test/AeigisTrade/.venv/bin/python -m pip_audit --format json`
- Summary: No known vulnerabilities reported by pip-audit

## Scope

The default core install (`requirements.txt`) excludes ccxt and orjson.
CCXT market-data support is an optional extra. Install it with
`pip install -e '.[ccxt]'`; orjson is pulled only by that extra.

## Findings

No known vulnerabilities were reported.
