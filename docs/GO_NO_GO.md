# GO / NO-GO — Aeigis Live-Readiness (Phase 8)

- **Assessment date:** 2026-12-10
- **Code under review:** commit `8234ede` (Phase 7) plus the review commit
- **Assessors:** automated engineering/security review (no human sign-off yet)
- **Inputs:** `SECURITY_REVIEW.md`, `RECOVERY_VERIFICATION.md`,
  `RISK_LIMIT_VERIFICATION.md`, `EVIDENCE_REVIEW.md`,
  `LIVE_READINESS_CHECKLIST.md`.

## VERDICT: **NO-GO**

Do **not** connect this system to real capital. The verdict is driven by missing
capabilities and missing evidence, not by any claim that the existing engines are
profitable.

## Why NO-GO

1. **No live execution or broker adapter.** There is no order-submit, cancel,
   status or reconciliation code; the forward package is PAPER-only and a test
   asserts no order path exists (`tests/unit/test_forward_engine.py:447-465`;
   `PROGRESS.md:212`; `DECISIONS.md:77`).
2. **No human approval / LIVE-mode workflow.** Spec §8 requires explicit
   authorization and per-trade approval; neither exists (`PROGRESS.md:212`,
   `DECISIONS.md:66`, `INTEGRATION.md:161-166`).
3. **No monitoring or alerts.** Spec §11 is entirely unbuilt; there is no `notify/`
   package.
4. **No journal/Notion integration.** Spec §10 is unbuilt; paper ledger exists but
   not the required journal/Notion sync (`DECISIONS.md:77`).
5. **Execution recovery is unbuilt.** No order idempotency, broker verification,
   partial-fill handling, safe shutdown or durable kill switch
   (`RECOVERY_VERIFICATION.md` §7).
6. **Risk state is not persisted and MCP risk inputs are caller-supplied.** A caller
   can understate losses/exposure or freshen stale data
   (`RISK_LIMIT_VERIFICATION.md` R4, R5, R6).
7. **Risk-rule gaps remain:** funding/swap costs unenforced (R1), correlation groups
   empty by default (R2), session filter 24/7 by default (R3), margin/liquidation
   heuristic (R7), no broker min-stop/spec-freshness checks (R10).
8. **Evidence is insufficient.** No broker credentials, no multi-week forward
   evidence, no real-data walk-forward/OOS. The real-data smoke produced **one**
   trade and is explicitly not proof (`EVIDENCE_REVIEW.md` §3).
9. **Security/dependency scans incomplete.** No CVE/SCA scan; broker key scopes
   unverified (`SECURITY_REVIEW.md` §8).
10. **Actual credentials/permissions unverified.** OANDA live tests skip without
    credentials; no exchange/broker account was validated.

## What is genuinely working (do not discard)

- Deterministic SMC, risk and backtest engines with direct reuse across
  backtest/paper (no forked strategy logic).
- Full risk matrix coverage for the core §5 limits (risk/trade, daily/weekly,
  concurrency, R:R, mandatory SL, no averaging/martingale/size-up, stale data,
  exposure, drawdown, consecutive losses, margin/liquidation, session, kill switch).
- Idempotent SQLite market-data and forward ledgers; restart-safe persistence.
- Reproducible, metadata-stamped backtest/paper reports.
- Env-only secrets, redaction, no withdrawal code path, and MCP approval restrictions.
- **443 passed, 5 skipped** at the review commit (5 skips = live OANDA tests without
  credentials).

## Prioritized gap list

### P0 — blocking for any real capital

| ID | Gap | Acceptance condition |
|---|---|---|
| P0-1 | Live execution + broker adapter (orders, cancel, status, fills) | Implemented and tested against a broker demo/paper account; every order carries a client id and a valid approved risk verdict |
| P0-2 | Human authorization + per-trade approval | Explicit LIVE mode flag + signed/recorded human approval event; no automated approval path |
| P0-3 | Order idempotency / duplicate prevention / reconciliation | Crash and duplicate-submit drills pass; local and broker positions reconcile after restart |
| P0-4 | Durable risk state and kill switch | SQLite `risk_state`; one-way persisted halt; server-hydrated risk inputs (no caller-supplied P&L/positions/freshness) |
| P0-5 | Monitoring/alerts (spec §11) | Alerts fire for stale data, disconnects, loss limits, drawdown, unexpected positions, rejects, SL/TP, errors; alerts are not treated as fill confirmation |
| P0-6 | Journal + audit trail (spec §10) | Every trade traceable to data, strategy version, risk verdict and decision; Notion optional/non-blocking |
| P0-7 | Recovery drills on execution path | Restart mid-flight, network loss, partial fills, duplicate submit all pass with audit trail intact |

### P1 — required before evidence can justify GO

| ID | Gap | Acceptance condition |
|---|---|---|
| P1-1 | Real multi-week PAPER evidence | Continuous session with persisted ledger, across trending and ranging regimes, including a restart |
| P1-2 | Real-data walk-forward/OOS | Selection on train/validation only; documented out-of-sample and stability results |
| P1-3 | Forward-vs-backtest divergence | No unresolved material divergence beyond configured tolerances |
| P1-4 | Realistic costs | Spread distribution, slippage, commissions and funding/swap modelled; crypto commission units fixed |
| P1-5 | Broker min-stop distance + spec freshness | Enforced by the risk engine |
| P1-6 | Dependency CVE scan + key-scope verification | Clean/recorded scan; read/trade-only, IP-restricted, no-withdrawal keys confirmed at venue |

### P2 — hardening

| ID | Gap | Acceptance condition |
|---|---|---|
| P2-1 | Default correlation map and session policy | Shipped, tested defaults appropriate for the traded universe |
| P2-2 | Venue-accurate maintenance margin/liquidation | Uses broker/exchange margin data |
| P2-3 | Lower conservative exposure default | Reviewed `max_total_exposure_pct` for live |
| P2-4 | MCP transport auth if exposed beyond localhost | Authenticated/isolated transport |
| P2-5 | Paper engine checkpoint/resume | Durable open positions/account/cursor after restart |

## Exact conditions required to reach GO

GO can only be recorded when **all** of the following are true and signed off by a
named human:

1. P0-1 … P0-7 complete and verified in a broker **demo/paper** environment.
2. P1-1 … P1-6 complete; evidence pack contains a multi-week PAPER run, real-data
   walk-forward/OOS, and forward-vs-backtest comparison with no unresolved divergence.
3. Full suite green (including new execution/recovery/security tests) with coverage
   reported and untested areas documented.
4. Security review re-run with no open critical/high findings; dependency CVE scan
   clean or findings explicitly accepted; broker keys confirmed read/trade-only and
   no-withdrawal.
5. Risk-limit matrix re-run against the assembled execution path; every §5 rule
   enforced with a passing test, including the flagged gaps (funding/swap,
   correlation defaults, durable state, min-stop/spec freshness).
6. Kill-switch drill and rollback-to-PAPER drill pass.
7. Written human GO decision recorded in this repository, with date, reviewer names
   and the exact commit/tag deployed.
8. Initial live deployment uses the smallest practical size and keeps per-trade
   human approval enabled (spec §9).

## Test status at this review

```
.venv/bin/python -m pytest -q
443 passed, 5 skipped in 37.54s
```

- The 5 skips are live OANDA connectivity tests that require
  `OANDA_API_TOKEN`/`OANDA_ACCOUNT_ID`; they skip cleanly, not fail.
- New review tests: 3 recovery + 6 security (see the individual review docs).
- No live orders were placed and no broker credentials were used in this review.
