---
name: smc-market-structure
description: Analyze swings, BOS, CHoCH and market structure.
---

# SMC Market Structure

Interpret the deterministic H4 market-structure output and explain it. You do
not compute swings, BOS, CHoCH, trend or range yourself.

## When to use

- The user asks for directional bias, trend, range, BOS or CHoCH.
- You need the structural context before evaluating an M15 setup.
- You must explain why the engine returned BULLISH, BEARISH or NEUTRAL.

## MCP tools

- `market_data_get` - fetch closed H4 candles from the configured adapter.
- `smc_analyze` - run the production H4/M15/M5 engine and read
  `bundle.bias`, `bundle.structure`, `bundle.order_blocks` and
  `bundle.conflicts`.

## Procedure

1. Call `market_data_get` for the requested symbol and timeframe.
2. Call `smc_analyze` with the returned closed candles for H4, M15 and M5.
3. Report the H4 `bias` and the structure trend.
4. Quote the engine `reasons` and relevant swing timestamps and prices.
5. If bias is NEUTRAL, say so. Never force a direction.

## Risk rule

Risk is enforced deterministically by the `risk_evaluate` tool. Never bypass,
disable or reinterpret a risk decision, and never claim a trade is approved
because the structure looks good.

## TODO

- The engine is the only source of structure. Do not invent levels or events.
- No separate `get_bias` MCP tool exists; use `smc_analyze`.
