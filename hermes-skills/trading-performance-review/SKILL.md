---
name: trading-performance-review
description: Review performance and find evidence-based fixes.
---

# Trading Performance Review

Review performance using evidence that actually exists. Historical evidence can
come from the deterministic backtester; journal and forward-test evidence is not
available yet.

## When to use

- The user asks for a performance review, recurring mistakes or improvements.
- You need to compare strategy metrics across symbols, sessions or regimes.
- You are tempted to infer live results from a backtest.

## MCP tools

- `backtest_run` - returns deterministic metrics, breakdowns, the baseline and a
  reproducible report.
- `market_data_get` - fetch the closed dataset used by a review.

## Procedure

1. Use `backtest_run` and cite the exact metrics and report metadata.
2. Separate historical evidence from live or paper evidence.
3. Identify recurring failure modes only where the data supports them.
4. Propose changes as versioned experiments that must be backtested and
   approved; never apply them automatically.

## Risk rule

Risk is enforced deterministically by `risk_evaluate`. Never bypass it and never
justify looser risk limits with a favourable sample.

## TODO

- TODO: journal-based trade review and mistake clustering.
- TODO: forward-test performance comparison and degradation detection.
- TODO: Notion performance dashboards.
