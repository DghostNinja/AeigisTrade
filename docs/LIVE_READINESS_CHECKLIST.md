# LIVE_READINESS_CHECKLIST — Aeigis (Phase 8)

- **Review date:** 2026-12-10
- **Code under review:** commit `8234ede` (Phase 7) plus review tests
- **Reference requirements:** `PROJECT_SPEC.md` §8, §11, §12, §13 Phase 8.
- **Status values:** PASS · PARTIAL · FAIL · UNBUILT · UNVERIFIED.
- A checked item is only PASS if code **and** a passing test/evidence exist.

## 1. Build and test quality

| Item | Status | Evidence |
|---|---|---|
| Full automated suite green | **PASS** | **443 passed, 5 skipped** in this review (skips are live OANDA tests without credentials) |
| Deterministic SMC/risk/backtest/paper paths | **PASS** | `tests/unit/test_risk_determinism.py:22-66`, `tests/unit/test_backtest_report.py:72-84`, `tests/unit/test_forward_engine.py:295-331` |
| Reproducible reports with config/code/data metadata | **PASS** | `src/aeigis/backtest/report.py:110-145`; `tests/unit/test_backtest_report.py:22-41` |
| Coverage documented, untested areas called out | **PARTIAL** | Phase notes in `PROGRESS.md`; no execution/journal/notify coverage because unbuilt |
| No matplotlib/hypothesis dependency for tests | **PASS** | `pyproject.toml:23-30`; suite runs without them |

## 2. Security

| Item | Status | Evidence |
|---|---|---|
| Secrets only via env / `.env` | **PASS (code)** | `src/aeigis/config/settings.py:59-81`; `.gitignore:2-4` |
| Secrets redacted in repr/errors/logs | **PASS (configured views)** | `src/aeigis/config/settings.py:28-56`; `tests/unit/test_settings.py:61-76`; `tests/unit/test_oanda_adapter.py:356-366` |
| No secrets committed | **PASS** | `git ls-files` shows only `.env.example`; no `.env` history; secret-pattern grep clean |
| No withdrawal/transfer capability | **PASS (by absence)** | No such code; read-only adapters `src/aeigis/adapters/oanda/adapter.py:127-321`, `src/aeigis/adapters/ccxt/adapter.py:123-283` |
| Actual broker key scopes verified read/trade-only | **UNVERIFIED** | No credentials; must be checked at venue |
| MCP cannot set limits/approval/kill switch | **PASS** | `src/aeigis/mcp/tools.py:66-105`, `:275-280`; `tests/unit/test_mcp_no_bypass.py:82-114` |
| REJECTED verdict immutable | **PASS** | `src/aeigis/risk/models.py:152-172`; `tests/unit/test_mcp_no_bypass.py:91-101` |
| Risk inputs hydrated from trusted state | **FAIL** | Caller supplies equity/P&L/positions/freshness (`src/aeigis/mcp/schemas.py:57-73`) — see `RISK_LIMIT_VERIFICATION.md` R4 |
| Authorization for live approval | **UNBUILT** | No approval/live path (`PROGRESS.md:212`, `DECISIONS.md:66`) |
| Dependency CVE scan | **FAIL / NOT RUN** | Only `uv pip check` (compatible packages); no pip-audit/safety/osv scan |

## 3. Recovery and persistence

| Item | Status | Evidence |
|---|---|---|
| Market-data SQLite survives restart | **PASS** | `src/aeigis/data/store.py:123-129`; `tests/unit/test_recovery_review.py:19-35` |
| Forward ledger survives restart | **PASS** | `src/aeigis/forward/store.py:203-213`; `tests/unit/test_recovery_review.py:38-63` |
| Re-run/re-ingest idempotent | **PASS** | `tests/unit/test_store.py:57-95`; `tests/unit/test_forward_store.py:110-118` |
| Backtest reproducible from scratch | **PASS** | `tests/unit/test_recovery_review.py:66-84` |
| Market-data network retry | **PASS (adapter level)** | `src/aeigis/adapters/retry.py:22-61`; `tests/unit/test_retry.py:15-99` |
| Paper session resumes from persisted state after crash | **UNBUILT** | Engine state in-memory `src/aeigis/forward/engine.py:212-249`; no checkpoint |
| Durable kill switch / risk state | **UNBUILT** | Request/env only `src/aeigis/risk/models.py:66`, `src/aeigis/mcp/tools.py:406-412` |
| Order idempotency / duplicate prevention | **UNBUILT** | No execution package; `tests/unit/test_forward_engine.py:447-465` |
| Broker verification / reconciliation / partial fills | **UNBUILT** | No orders/fills/reconciliation code |
| Safe shutdown of live orders / emergency halt | **UNBUILT** | No execution layer; only in-process/env kill switch |

## 4. Risk limits

| Item | Status | Evidence |
|---|---|---|
| Per-trade 0.5%, daily 2%, weekly, concurrent 2, R:R ≥ 2, SL | **PASS** | `src/aeigis/risk/engine.py:158-265`, `:431-439`, `:558-585`; `RISK_LIMIT_VERIFICATION.md` matrix |
| No averaging/martingale/post-loss size-up | **PASS** | `src/aeigis/risk/engine.py:470-556`; `tests/unit/test_risk_engine.py:136-235` |
| Stale/incomplete data block | **PASS (input-dependent)** | `src/aeigis/risk/engine.py:122-149`; `tests/unit/test_risk_engine.py:31-49` |
| Max total exposure | **PASS (default 1000%, see gap)** | `src/aeigis/risk/engine.py:398-429`; `src/aeigis/risk/config.py:112` |
| Correlated exposure | **PARTIAL (default groups empty)** | `src/aeigis/risk/engine.py:441-468`; `src/aeigis/risk/config.py:114` |
| Drawdown / consecutive losses | **PASS** | `src/aeigis/risk/engine.py:502-510`, `:587-604` |
| Margin / liquidation distance | **PARTIAL (heuristic)** | `src/aeigis/risk/engine.py:606-665` |
| Session filter | **PARTIAL (default 24/7)** | `src/aeigis/risk/engine.py:41-46`, `:151-152`; `src/aeigis/risk/config.py:118` |
| Kill switch | **PARTIAL (not durable)** | `src/aeigis/risk/engine.py:88-97`; `src/aeigis/mcp/tools.py:406-412` |
| Funding/swap costs | **FAIL / UNENFORCED** | Spec fields exist (`src/aeigis/contracts/market.py:139-141`) but unused |
| Broker min-stop-distance & spec freshness | **FAIL / UNENFORCED** | Not implemented (`src/aeigis/risk/engine.py:99-120`, `:158-179`) |
| Submit-time verdict re-validation gate | **UNBUILT** | No live execution submitter |

## 5. Evidence

| Item | Status | Evidence |
|---|---|---|
| Historical backtest engine | **PASS (engine)** | `src/aeigis/backtest/`; `BACKTEST_NOTES.md` |
| Metrics and breakdowns | **PASS** | `src/aeigis/backtest/metrics.py:1-280` |
| Real-data limited smoke run | **DONE (not proof)** | 1 trade on SOL/USDT; `EVIDENCE_REVIEW.md` §3 |
| Walk-forward/OOS on real data | **FAIL** | Library exists (`src/aeigis/backtest/splits.py`) but not run for this review |
| Multi-week forward/paper evidence | **FAIL** | No continuous session evidence |
| Forward-vs-backtest divergence report | **PARTIAL** | Code exists (`src/aeigis/forward/comparison.py`); no real multi-week run |
| Behaviour-drift report | **PARTIAL** | Code exists (`src/aeigis/forward/behavior.py`); no real multi-week run |
| Statistical confidence / minimum sample defined | **FAIL** | No thresholds met/defined |
| Realistic costs incl. funding/swap/slippage distribution | **FAIL** | `BACKTEST_NOTES.md` §2; `EVIDENCE_REVIEW.md` §5 |

## 6. Live execution and operations

| Item | Status | Evidence |
|---|---|---|
| RESEARCH and PAPER modes | **PARTIAL** | Research utilities + PAPER engine; no explicit mode switch |
| LIVE mode disabled by default | **PASS (by absence)** | No live path exists |
| Explicit human authorization to enter LIVE | **UNBUILT** | No mode/authorization artifact |
| Per-trade human approval + pre-trade display | **UNBUILT** | No approval UI/workflow |
| Order submission, status, cancellation | **UNBUILT** | No execution package |
| Duplicate-order prevention / idempotency | **UNBUILT** | No `client_order_id` path |
| Broker-side execution verification | **UNBUILT** | None |
| Reconciliation of local vs broker positions | **UNBUILT** | None |
| Handling rejected/delayed/partial fills | **UNBUILT** | None |
| Network-failure recovery for in-flight orders | **UNBUILT** | None |
| Safe shutdown/restart of live system | **UNBUILT** | None |
| Monitoring and alerts (spec §11) | **UNBUILT** | No `notify/` package |
| Trading journal + Notion sync (spec §10) | **UNBUILT** | No `journal/` package; `DECISIONS.md:77`, `INTEGRATION.md:161-166` |
| Audit trail for every decision/execution | **PARTIAL** | Backtest/paper ledgers + risk records; no execution/audit log |

## 7. Broker and environment

| Item | Status | Evidence |
|---|---|---|
| Broker/exchange credentials provided | **FAIL** | `.env` absent; OANDA live tests skip |
| Verified symbol specs / fees / leverage from the intended venue | **PARTIAL** | CCXT public specs tested (`tests/integration/test_ccxt_public.py:84-91`); no live broker account |
| MT5 path | **UNBUILT (deferred)** | `DECISIONS.md:7-19` |
| Live account with read-only key validation | **UNVERIFIED** | No credentials |

## 8. Checklist verdict

- **PASS:** build/tests, deterministic engines, reproducible reports, env-only
  secrets/redaction, no-withdrawal-by-absence, MCP approval restrictions, data/paper
  restart idempotency, core risk rules.
- **PARTIAL:** risk input provenance, correlation/session defaults, margin model,
  kill-switch durability, forward evidence, audit trail.
- **FAIL/UNBUILT:** live execution, human authorization, order idempotency,
  reconciliation, monitoring/alerts, journal/Notion, durable risk state, funding/swap,
  real multi-week forward evidence, CVE scan, broker credentials.

**This checklist does not support a LIVE deployment.** See `GO_NO_GO.md`.
