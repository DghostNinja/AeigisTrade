---
name: smc-mtf-analysis
description: Coordinate H4, M15 and M5 analysis and conflicts.
---

# SMC Multi-Timeframe Analysis

Coordinate the H4 bias, M15 setup and M5 confirmation and explain any
timeframe conflicts reported by the engine.

## When to use

- The user asks for a full multi-timeframe analysis.
- H4 bias and M15 structure appear to disagree.
- You need to know whether the M5 confirmation still matches the setup.

## MCP tools

- `market_data_get` - fetch closed H4, M15 and M5 candles.
- `smc_analyze` - run `smc.mtf.analyze` and read `bias`, `setup`,
  `confirmation` and `conflicts`.

## Procedure

1. Fetch closed candles for all three timeframes with `market_data_get`.
2. Call `smc_analyze` once with all candle sets and the same `as_of`.
3. State the H4 bias first, then the M15 setup, then the M5 confirmation.
4. If `conflicts` is non-empty, explain each conflict and do not force a setup.
5. If any timeframe is missing or stale, fail safely and say NO TRADE.

## Risk rule

Risk is enforced deterministically by the `risk_evaluate` tool. Never bypass it.
A clean multi-timeframe alignment is analysis only, not approval.

## TODO

- Timeframe rules are versioned strategy config. Do not alter them through
  prompts or extra MCP arguments.
