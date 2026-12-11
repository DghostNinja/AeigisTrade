# APPROVALS - Human Trade Approval Gate

The risk engine decides whether a trade is allowed. A human then decides whether
an allowed trade should proceed. These are separate gates:

1. **Risk approval** (`aeigis.risk.engine.evaluate`) is deterministic and final.
   A risk-REJECTED proposal is stored as `RISK_REJECTED` and can **never** be
   approved by a human.
2. **Human approval** (`aeigis.approval`) starts only after risk approval. The
   proposal waits in `PENDING_APPROVAL` until a named human approves or rejects
   it. Only `APPROVED` records may reach execution.

The CLI never places, simulates, or confirms an order. It only reads and writes
the durable approval ledger and the hash-chained journal audit.

## Proposal lifecycle

```
risk evaluate
   |-- REJECTED --> RISK_REJECTED (immutable; can never become APPROVED)
   |-- APPROVED --> PENDING_APPROVAL
                       |-- approve --> APPROVED (human_authorized=True)
                       |-- reject  --> REJECTED (human_authorized=True)
```

Every transition is appended to `approval_events` in SQLite. The service also
appends a hash-chained `audit_log` row to the journal, so the decision trail is
tamper-evident even after a restart.

## Commands

Entry points (the module form always works):

```
aeigis-approval ...
python -m aeigis.approval ...
```

Global options:

```
--db PATH           approval SQLite file
                    default: AEIGIS_APPROVAL_DB, AEIGIS_DB_PATH,
                    or data/aeigis_approvals.db
--journal-db PATH   journal/audit SQLite file
                    default: AEIGIS_JOURNAL_DB, or the same file as --db
```

List everything waiting for a human, with instrument, side, entry, stop loss,
take profit, size, R multiple, risk verdict, and the proposal reason:

```
aeigis-approval pending
aeigis-approval pending --json
```

Show one proposal plus its full decision trail:

```
aeigis-approval show <proposal_id>
aeigis-approval show <proposal_id> --json
```

Approve a pending proposal as a named human:

```
aeigis-approval approve <proposal_id> --actor "Alice" --reason "chart reviewed"
```

Reject a pending proposal as a named human. A reason is mandatory:

```
aeigis-approval reject <proposal_id> --actor "Alice" --reason "spread too wide"
```

Create a demo proposal for testing and demos. It runs the real risk engine and
only queues the proposal when risk approves it:

```
aeigis-approval propose \
  --symbol EUR/USD --side LONG \
  --entry 1.1000 --sl 1.0950 --tp 1.1100 \
  --size 0.10 --equity 10000
```

`sample` is an alias for `propose`. Useful options: `--venue`, `--mode`, and
`--proposal-id` (use it to make demo reruns idempotent). `--size` must respect
the instrument volume step implied by the demo spec; the per-trade risk budget
is derived from `--size` and `--equity` and must stay at or below 2%.

## Hard rules

- **Risk rejection is permanent.** `approve` on a `RISK_REJECTED` proposal exits
  non-zero and changes nothing.
- **A human is required.** `--actor` must be non-empty. Names that look
  automated (`system`, `engine`, `ai`, `bot`, `auto`, `cron`, and their
  `system:`/`ai:`/`engine:` prefixes) are refused by the approval service.
- **Decisions are idempotent.** Approving an already approved proposal, or
  rejecting an already rejected one, prints `already-decided`, appends no new
  event, and writes no new audit row. Conflicting transitions (approve after a
  human rejection, reject after approval) exit non-zero.
- **Durability.** Proposals, decisions, and audits live in SQLite. Restarting
  the process does not lose a decision.
- **No bypass.** The human gate is separate from the risk verdict. It cannot
  turn a risk rejection into an approval, and it cannot execute an order.

## How a proposal reaches PENDING_APPROVAL

The shared bridge is `aeigis.approval.proposals.record_trade_proposal`, which
maps an existing SMC `TradeProposal` plus its `RiskDecision` and calls
`TradeApprovalService.register`. Nothing about risk or approval is duplicated.

- The PAPER forward engine accepts an optional `approval_service`; when supplied,
  every risk-approved proposal is recorded as `PENDING_APPROVAL` while paper
  fills continue unchanged. The proposal id, rationale, setup id, data
  reference, strategy version, and config hash are carried into the ledger and
  the `PROPOSED` event.
- The `propose`/`sample` CLI command builds a demo request, evaluates it through
  `aeigis.risk.engine.evaluate`, and uses the same bridge. A rejected demo
  request is reported and **not** queued.
- When the proposal goes pending, `TradeApprovalService` emits the existing
  `APPROVAL_REQUIRED` alert through `aeigis.notify`. Alerts are notifications,
  never execution confirmations.

## Hermes on Telegram

Hermes can run these CLI commands on the user's spoken instruction. The human
gate is therefore:

1. Hermes shows the pending proposal (for example `aeigis-approval pending`).
2. The user says "approve" or "reject" in chat, with a reason for rejection.
3. Hermes runs the audited CLI command with the user's name as `--actor`, for
   example:
   `aeigis-approval approve SAMPLE:EUR/USD:LONG:20261211T120000Z --actor "Alice"`.
4. The result is recorded in SQLite and the hash-chained audit before Hermes
   reports it back.

Hermes must not invent an actor, auto-approve, or claim that an alert is a fill.
If the risk verdict was `RISK_REJECTED`, the CLI refuses approval and Hermes
reports that the trade stays blocked.

## Tests

`tests/unit/test_approval_cli.py` covers pending/show, approve and reject happy
paths and errors, the immutable risk rejection, idempotent re-decisions, audit
chain verification, restart persistence, the `APPROVAL_REQUIRED` alert, and the
PAPER proposal wiring. The existing MCP no-bypass suite remains unchanged and
must stay green.
