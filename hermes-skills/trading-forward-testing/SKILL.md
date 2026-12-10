---
name: trading-forward-testing
description: Monitor paper trades against historical results.
---

# Trading Forward Testing

Forward testing is NOT built in Phase 6. This skill exists so the capability is
documented honestly rather than simulated or invented.

## When to use

- The user asks for paper trading, live signal monitoring or forward results.
- Someone asks to compare forward performance with a backtest.
- A workflow tempts you to describe paper fills that never happened.

## MCP tools

- None yet. No forward-test MCP tool is exposed.
- `smc_analyze` and `risk_evaluate` may be used for live-style analysis, but
  they do not create paper trades or record forward performance.

## Procedure

1. State plainly that forward testing and paper execution are not built.
2. Do not invent paper trades, fills, P&L or forward-test statistics.
3. If the user wants analysis, use `smc_analyze` and `risk_evaluate` and label
   the output as research only.
4. Point to the Phase 7 plan for live-data paper trading.

## Risk rule

Risk is enforced deterministically by `risk_evaluate`. Never bypass it. No
forward-test or live order path exists, so nothing can be approved or executed
through this skill.

## TODO

- TODO: forward-testing/paper-trading engine (Phase 7).
- TODO: signal, rejected-setup and missed-opportunity recording.
- TODO: predicted-versus-actual execution comparison.
