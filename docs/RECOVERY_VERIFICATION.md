# RECOVERY_VERIFICATION — Aeigis (Phase 8)

- **Review date:** 2026-12-10
- **Code under review:** commit `8234ede` (Phase 7) plus the review tests named below
- **Scope:** safe restart, network-failure recovery, idempotency, SQLite state
  persistence, and backtest/forward reproducibility after restart.
- **Rule:** execution-side recovery is reported as **UNBUILT** where no code
  exists. Nothing below claims live-order recovery.

## 1. Verdict

| Capability | Status | Basis |
|---|---|---|
| Market-data SQLite survives restart | **VERIFIED** | schema + new reopen test |
| Forward paper ledger survives restart | **VERIFIED** | upsert schema + new reopen/rerun test |
| Re-ingest / re-run is idempotent | **VERIFIED** | unique constraints + upserts + tests |
| Backtest reproducible from a fresh run | **VERIFIED** | hashes + new fresh-run test |
| Paper engine resumes an interrupted session from persisted state | **UNBUILT** | engine state is in-memory only |
| Network-failure retry for market-data calls | **VERIFIED (adapter level)** | `with_retries` + adapter tests |
| Order/execution recovery (duplicate prevention, reconciliation, partial fills) | **UNBUILT** | no execution module/table exists |
| Durable kill switch / risk-state recovery | **UNBUILT** | request/env only; no `risk_state` table |
| Live session crash recovery | **UNBUILT** | no live execution or orchestration exists |

**Recovery conclusion:** the data and PAPER/backtest layers are restart-safe and
reproducible. The execution side required by `PROJECT_SPEC.md` §8 is not built, so
live recovery cannot be verified and must block GO.

---

## 2. Safe restart

### 2.1 Market-data store

- SQLite is opened with WAL, foreign keys and a 5s busy timeout:
  `src/aeigis/data/store.py:119-129`.
- Schema is created idempotently with `CREATE TABLE IF NOT EXISTS`:
  `src/aeigis/data/store.py:20-92`.
- Writes use unique keys plus upserts, so replay after a restart cannot duplicate
  rows: `src/aeigis/data/store.py:94-109`, `:225-250`, `:142-192`, `:347-368`.
- Existing tests cover double/partial writes, closed-flag monotonicity and
  read-back equality: `tests/unit/test_store.py:57-95`, `:16-29`.
- **New review test** closes the store, reopens the same file, verifies all candles
  and exact OHLC are still present, then re-ingests and verifies the count is
  unchanged: `tests/unit/test_recovery_review.py:19-35`.

### 2.2 Forward paper ledger

- The forward schema is created idempotently and uses WAL/busy timeout:
  `src/aeigis/forward/store.py:26-185`, `:203-213`.
- Sessions, evaluations, signals, decisions, trades, misses and equity are
  upserted on natural keys (e.g. `UNIQUE(session_id, …)`):
  `src/aeigis/forward/store.py:225-265`, `:287-325`, `:328-361`, `:364-404`,
  `:407-456`, `:458-543`, `:546-582`, `:585-609`.
- Existing test proves re-running the same session is idempotent on counts and
  trades: `tests/unit/test_forward_store.py:110-118`.
- Existing test proves the live cycle and polling runner persist to the journal:
  `tests/unit/test_forward_live.py:236-259`.
- **New review test** closes the ledger, reopens it, verifies session/counts
  survive, re-runs the same dataset/session, verifies no duplicate rows and an
  identical result/snapshot: `tests/unit/test_recovery_review.py:38-63`.

### 2.3 Paper engine restart limitation (UNBUILT)

- `PaperEngine` keeps all mutable state in memory: runtimes, open trades, seen
  proposals, processed timestamps, account: `src/aeigis/forward/engine.py:212-249`.
  There is no `load`/`restore`/checkpoint API.
- `LivePaperRunner` holds the engine in memory and re-bootstraps from freshly
  fetched candles on a new process: `src/aeigis/forward/live.py:191-228`.
- `ForwardLog` is a ledger, not an engine checkpoint: it records outcomes but the
  engine never reads it back to rebuild open positions/account state.
- Consequence: after a process restart, a PAPER session cannot resume mid-flight;
  it must replay history (which is deterministic but not a live resume). This is
  acceptable for research/paper evidence, but **not** for live execution recovery.

---

## 3. Network-failure recovery

- Shared retry helper applies jittered exponential backoff to transport failures
  and retryable venue statuses (429/500/502/503/504), and converts exhausted
  failures to typed errors: `src/aeigis/adapters/retry.py:22-61`.
- OANDA retries transport/5xx, fails fast on 401/403/404, and never includes the
  token in errors: `src/aeigis/adapters/oanda/adapter.py:96-124`.
- CCXT classifies auth/bad-symbol/rate-limit/network errors and routes transient
  ones through the same retry helper: `src/aeigis/adapters/ccxt/adapter.py:89-121`.
- Tests cover retry success, exhaustion, 429 rate limit, non-retryable errors and
  transport failures: `tests/unit/test_retry.py:15-99`,
  `tests/unit/test_oanda_adapter.py:372-426`,
  `tests/unit/test_ccxt_adapter.py:299-347`.
- Fail-safe behaviour: missing/empty venue data raises `DataUnavailableError`;
  stale/incomplete data is rejected by the risk engine:
  `src/aeigis/adapters/oanda/adapter.py:150-178`,
  `src/aeigis/risk/engine.py:122-149`,
  `tests/unit/test_risk_engine.py:31-49`.
- The real-network paper smoke test **skips** (never fails the suite) on any
  connectivity error: `tests/unit/test_forward_live.py:277-311`.
- **Limitation:** retries are per-call; there is no resumable ingestion job, no
  cursor persisted, and no mid-session data-gap repair beyond re-fetch/upsert.

---

## 4. Idempotency

| Path | Mechanism | Evidence |
|---|---|---|
| Candle/instrument/ticker writes | unique keys + `ON CONFLICT … DO UPDATE` | `src/aeigis/data/store.py:94-109`, `:142-192`, `:347-368`; `tests/unit/test_store.py:57-95`, `:174-181` |
| Forward records | unique `(session_id, …)` + upsert | `src/aeigis/forward/store.py:43-185`; `tests/unit/test_forward_store.py:110-118`; new `tests/unit/test_recovery_review.py:38-63` |
| Forward decisions | one proposal evaluated once; `seen` set prevents re-entry | `src/aeigis/forward/engine.py:239`, `:402-405`; `tests/unit/test_forward_engine.py:295-331` |
| Forward timestamps | `processed`/`_last_processed` prevents double processing | `src/aeigis/forward/engine.py:241`, `:278-287`; `tests/unit/test_forward_live.py:177-202` |
| Backtest/paper IDs | deterministic proposal/trade/signal IDs from config/setup/time | `src/aeigis/backtest/proposals.py` (proposal id), `src/aeigis/backtest/account.py:243`, `src/aeigis/forward/engine.py:153` |
| Order submission | **UNBUILT** — no `client_order_id`, duplicate-order prevention or reconciliation | no execution package; `tests/unit/test_forward_engine.py:447-465` asserts no order path |

**Caveat (out-of-order candles):** `advance()` skips a timestamp that is not newer
than `_last_processed` (`src/aeigis/forward/engine.py:278-287`). A late/backfilled
candle older than the last processed close is therefore silently ignored. Ingest
closed candles in chronological order (or restart/replay) to avoid this.

---

## 5. State persistence (SQLite)

### 5.1 What is persisted

- Market data: `symbols`, `candles`, `tickers`, `data_quality`:
  `src/aeigis/data/store.py:20-92`.
- Paper/forward evidence: `forward_sessions`, `forward_evaluations`,
  `forward_signals`, `forward_decisions`, `forward_paper_trades`, `forward_missed`,
  `forward_equity`: `src/aeigis/forward/store.py:26-185`.
- SQLite is WAL-mode and is the local source of truth:
  `src/aeigis/data/store.py:1-5`, `:123-129`;
  `src/aeigis/forward/store.py:1-7`, `:203-213`.

### 5.2 What is NOT persisted

- No `risk_state` table (daily/weekly loss, consecutive losses, peak equity, kill
  switch). Risk limits are supplied per request:
  `src/aeigis/risk/models.py:54-66`; the only kill-switch source is a request field
  or the MCP env var (`src/aeigis/mcp/tools.py:406-412`).
- No `orders`, `fills`, `reconciliations`, `decision_transitions`, `journal_entries`
  or `audit_log` tables. None of those modules exist under `src/aeigis`
  (`PROGRESS.md:212`, `DECISIONS.md:66`, `DECISIONS.md:77`).
- The backtester's account/equity state is in-memory; it is reproducible from the
  dataset/config but not resumable mid-run (`src/aeigis/backtest/engine.py:50-120`).

---

## 6. Backtest / forward reproducibility after restart

- Strategy, risk and backtest configs are frozen and SHA-256 hashed:
  `src/aeigis/smc/config.py:39-53`, `src/aeigis/risk/config.py:174-176`,
  `src/aeigis/backtest/config.py:102-112`.
- Reports embed engine/code/git versions, config/SMC/risk hashes, dataset
  reference and data period: `src/aeigis/backtest/report.py:110-145`;
  tested at `tests/unit/test_backtest_report.py:22-41`.
- Report JSON is deterministic and matches a golden hash:
  `tests/unit/test_backtest_report.py:72-84`, `:112-119`.
- Paper replay is deterministic and incremental feed equals one-shot replay:
  `tests/unit/test_forward_engine.py:295-331`.
- Backtest truncation/injection tests prove future candles do not change past
  decisions: `tests/unit/test_backtest_engine.py:141-186`.
- **New review test** runs the backtester twice from scratch on the same
  dataset/config and asserts identical report JSON, config hash and metrics:
  `tests/unit/test_recovery_review.py:66-84`.
- **New review test** reopens a persisted forward ledger and re-runs the session,
  asserting identical trades/snapshot: `tests/unit/test_recovery_review.py:38-63`.

**Caveat:** re-running a full backtest is O(n²)-ish because SMC is recomputed over
history on every M5 close (`BACKTEST_NOTES.md` §3). This is deterministic but slow;
there is no checkpoint/resume for long backtests.

---

## 7. Execution-side recovery — UNBUILT

The following `PROJECT_SPEC.md` §8 requirements have **no implementation** and
therefore cannot pass any drill:

- No live order adapter or order-routing code.
- No `client_order_id` idempotency key or duplicate-order prevention.
- No broker-side execution verification or fill reconciliation.
- No handling of rejected/delayed/partially-filled orders.
- No safe shutdown that drains/cancels live orders.
- No durable emergency halt (only an in-process/env kill switch).
- No network-failure recovery for in-flight orders.
- No local-vs-broker position reconciliation.

This is consistent with the phase records: `PROGRESS.md:177`, `PROGRESS.md:212`,
`DECISIONS.md:66`, `DECISIONS.md:77`, `INTEGRATION.md:14`,
`INTEGRATION.md:161-166`.

---

## 8. Recovery tests added by this review

| Test | Property |
|---|---|
| `tests/unit/test_recovery_review.py:19-35` | market-data store survives close/reopen; re-ingest idempotent |
| `tests/unit/test_recovery_review.py:38-63` | forward ledger survives close/reopen; re-run idempotent and identical |
| `tests/unit/test_recovery_review.py:66-84` | backtest fresh-run reproducibility |

**Result:** 3 new tests pass; full suite **443 passed, 5 skipped**.

---

## 9. Required work before execution recovery can be claimed

1. Persist risk state and a durable, auditable kill switch.
2. Build an execution adapter with `client_order_id` idempotency, submit-time
   re-validation, broker verification and reconciliation.
3. Add a resumable ingestion/paper checkpoint (cursor + open positions/account).
4. Add crash/restart, duplicate-submit, partial-fill and network-partition drills
   against the execution path.
5. Run a multi-day PAPER session with a real persisted ledger and restart it
   mid-session to prove continuity.
