---
name: trading-risk-manager
description: Enforce deterministic risk limits and verdicts.
---

# Trading Risk Manager

Explain and apply the independent deterministic risk engine. The engine, not
the AI, computes position size, monetary risk, R:R and the verdict.

## When to use

- A proposal needs risk validation before any further step.
- The user asks whether a trade is allowed, how large it can be, or why it failed.
- Daily loss, exposure, concurrency, drawdown or session limits are relevant.

## MCP tools

- `risk_evaluate` - the only tool that returns a risk decision. It uses the
  server-owned `RiskConfig` and kill switch.
- `smc_analyze` - optional, for the analysis context referenced by a proposal.

## Procedure

1. Assemble the proposal inputs: symbol, venue, side, entry, stop loss, take
   profit, verified symbol spec, account equity/balance and market timestamps.
2. Call `risk_evaluate` exactly once for the proposal.
3. Report `outcome`, `final_volume`, `monetary_risk`, `effective_rr`, every
   failed check and `reasons` verbatim.
4. If the verdict is REJECTED, the trade is not allowed. There is no override.

## Risk rule

Risk is enforced deterministically by `risk_evaluate`. Never bypass it, never
invent or change limits, never disarm the kill switch, and never present a
REJECTED verdict as approved. The MCP layer exposes no approval override.

## TODO

- No tool sets risk limits or marks a trade approved. Do not ask for one.
- Live execution and account mutation are not built in Phase 6.
