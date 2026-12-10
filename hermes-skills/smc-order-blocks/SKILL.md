---
name: smc-order-blocks
description: Identify order blocks, lifecycle and invalidation.
---

# SMC Order Blocks

Explain order blocks produced by the deterministic engine, including the
originating BOS, boundaries, displacement and mitigation state.

## When to use

- The user asks for order blocks, mitigation, freshness or invalidation.
- You need to identify the M15 zone that created a setup.
- You must explain whether price has already mitigated a zone.

## MCP tools

- `market_data_get` - fetch closed M15 candles for the symbol.
- `smc_analyze` - read `bundle.order_blocks` and `bundle.setup` from the
  production SMC pipeline.

## Procedure

1. Fetch the closed candles with `market_data_get`.
2. Call `smc_analyze` and read each order block's `origin_event_id`,
   `direction`, `high`, `low`, `status`, `mitigation_times` and
   `invalidated_time`.
3. Report the lifecycle exactly as returned:
   FRESH, PARTIALLY_MITIGATED, FULLY_MITIGATED or INVALIDATED.
4. Link every order block to the BOS/CHoCH that created it.
5. Mark invalidated or stale order blocks clearly; do not reuse them.

## Risk rule

Risk is enforced deterministically by the `risk_evaluate` tool. Never bypass it
and never treat a fresh or unmitigated order block as trade approval.

## TODO

- Order-block definitions and freshness rules are versioned strategy config.
  Do not change them through prompts or MCP arguments.
