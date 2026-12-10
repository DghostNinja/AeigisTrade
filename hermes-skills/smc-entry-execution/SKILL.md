---
name: smc-entry-execution
description: Evaluate retests, M5 confirmation and proposals.
---

# SMC Entry and Execution

Evaluate whether an M15 setup has a valid M5 confirmation and assemble a
proposal for the independent risk engine. You never place or approve an order.

## When to use

- Price has returned to an M15 order block and the user asks about entry.
- You must decide whether a bare touch, rejection or micro-BOS is enough.
- You need an entry, stop loss and take profit for risk evaluation.

## MCP tools

- `smc_analyze` - read `confirmation.entry_confirmed`,
  `confirmation.rejection_ok`, `setup_still_valid` and the M15 order block.
- `risk_evaluate` - submit the resulting proposal to the deterministic risk
  engine and return its verdict.

## Procedure

1. Confirm the original H4 bias and M15 setup are still valid.
2. Treat a bare zone touch as insufficient. Require the engine's rejection and
   confirmation fields to be true.
3. Derive entry from the confirmed M5 close, stop loss from the order-block
   boundary and target from the configured reward multiple.
4. Call `risk_evaluate` and report its `approved` / `outcome` unchanged.
5. If the engine rejects the proposal, report REJECTED and the failed checks.

## Risk rule

Risk is enforced deterministically by `risk_evaluate`; it is the sole authority.
Never bypass it, never set risk values yourself, and never claim a trade is
approved without an APPROVED verdict.

## TODO

- Live and paper execution are NOT built in Phase 6. No MCP tool approves,
  submits or closes orders. Do not claim an order was placed.
