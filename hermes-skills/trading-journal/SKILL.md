---
name: trading-journal
description: Record analyses, decisions, trades and lessons.
---

# Trading Journal

The SQLite and Notion trading journal is NOT built in Phase 6. This skill exists
so the missing capability is marked as TODO instead of fabricated.

## When to use

- The user asks to log a setup, decision, trade, screenshot or lesson.
- The user asks for the journal history or a Notion sync.
- Someone expects a trade record that does not exist yet.

## MCP tools

- None yet. No journal MCP tool is exposed.
- Analysis context may come from `smc_analyze` and risk context from
  `risk_evaluate`, but neither persists a journal entry.

## Procedure

1. State plainly that the journal database and Notion sync are not built.
2. Do not invent journal rows, trade IDs, screenshots or Notion pages.
3. You may summarise the analysis and risk verdict in the conversation and
   label it as unrecorded.
4. Point to PROJECT_SPEC section 10 for the planned journal schema.

## Risk rule

Risk is enforced deterministically by `risk_evaluate`. Never bypass it and never
record a REJECTED proposal as an approved trade.

## TODO

- TODO: SQLite journal schema and write path.
- TODO: optional, failure-tolerant Notion synchronisation.
- TODO: screenshots, weekly and monthly reports.
