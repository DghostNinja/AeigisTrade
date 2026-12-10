# IMPLEMENTATION_PLAN — Phased Delivery Plan

Mapped 1:1 to `PROJECT_SPEC.md` §13 Phases 1–9. Each phase lists tasks, acceptance criteria (AC), and test strategy. Phase gates are hard: a phase does not close until its AC are met and its tests pass. No trading/application code is written before Phase 2.

Legend: **AC** = acceptance criteria, **TS** = test strategy.

---

## Phase 1 — Discovery and architecture  *(current phase)*

**Tasks**
1.1 Inspect environment: Python version, pandas/numpy/sqlite3/ccxt availability, MetaTrader5-on-Linux feasibility, MCP tooling, Notion API reachability. → *Done; see ARCHITECTURE.md §1.*
1.2 Identify platform constraints and workarounds for MT5 on Linux. → *Done; ARCHITECTURE.md §2.*
1.3 Define module boundaries, dependency rules, and repository layout. → *Done; ARCHITECTURE.md §3.*
1.4 Define normalized data contracts (market, analysis, proposal/risk, execution). → *Done; ARCHITECTURE.md §4.*
1.5 Design adapter boundary (MT5 vs CCXT), deterministic SMC engine, isolated risk engine, MCP boundaries, SQLite schema outline. → *Done; ARCHITECTURE.md §5–10.*
1.6 Review integration documentation (OpenCode MCP config format, Hermes skills format, CCXT API, Notion API, MT5 Python API docs). *(doc review recorded as notes in this plan/architecture; performed during execution of Phase 1).*
1.7 Establish dependency policy: dedicated virtualenv, pinned lockfile, Python 3.14 compatibility verification.

**AC**
- `ARCHITECTURE.md` and `IMPLEMENTATION_PLAN.md` exist and cover all §13 Phase 1 bullets.
- Environment findings are factual (verified by commands, not assumed), including the Windows-only status of the MetaTrader5 package.
- Data contracts and module boundaries are specified at the level of types and dependency rules.
- Zero trading/application code committed (only docs).

**TS**
- Doc review checklist against spec §13 Phase 1 bullet list.
- Environment verification commands re-runnable and recorded (idempotent discovery script may be added later under `tools/`, not required in Phase 1).

**Gate → Phase 2:** human review of both documents.

---

## Phase 2 — Market data infrastructure

**Tasks**
2.1 Project scaffolding: package layout per ARCHITECTURE §3, virtualenv + pinned deps (pandas, numpy, ccxt, pydantic, mcp, pytest, hypothesis), lint/typecheck config, CI-ready test runner.
2.2 Implement `contracts/` models with validation.
2.3 Implement `MockBrokerAdapter` + `PaperBrokerAdapter` (deterministic, fixture-driven).
2.4 Implement `CCXTAdapter` (candles, ticker, symbol specs; spot + futures config; rate limiting; typed errors).
2.5 Design and implement **mt5-bridge** protocol + `MT5Adapter` client (Windows-side wrapper deferred to bridge-host availability; client fully testable against a mock bridge HTTP server).
2.6 SQLite store: candles/symbols/tickers tables, upsert semantics, dedup, WAL, migrations runner.
2.7 Data validation & freshness: OHLC invariants, timestamp alignment (UTC, timeframe anchoring), closed-candle flags, staleness detector.
2.8 Ingestion service: historical backfill + incremental polling with recovery after network interruption.

**AC**
- Identical request fixtures produce byte-identical normalized `Candle` objects across adapters (shared contract test suite).
- Historical backfill for one crypto symbol and one (mocked) MT5 symbol stored and re-read from SQLite with zero loss/duplication.
- Freshness checker flags stale data; ingestion recovers automatically from a simulated network drop.
- Symbol specs are fetched and verified before any sizing use (fields per ARCHITECTURE §4.1).
- MT5 path: adapter passes full contract test suite against mock bridge; real-bridge test marked `manual` and documented.

**TS**
- Unit: normalization, validation, alignment, dedup.
- Contract tests per adapter (recorded cassettes for CCXT; mock bridge for MT5).
- Integration: backfill → store → read-back round trip; kill network mid-ingest and assert recovery.
- Malformed-data suite: missing candles, out-of-order timestamps, zero/negative prices, wrong timeframe stamps.

**Gate → Phase 3:** data layer green; no strategy code yet.

---

## Phase 3 — Deterministic SMC engine

**Tasks**
3.1 `smc/config.py`: frozen, versioned `SMCConfig` + `config_hash`.
3.2 Swing detection (configurable) with closed-candle gating.
3.3 Structure: BOS, CHoCH, trend/range classification; H4 `BiasResult` (incl. NEUTRAL).
3.4 Liquidity: pools, premium/discount, FVG.
3.5 Order blocks: identification from BOS/displacement, origin linkage, lifecycle (FRESH/PARTIAL/FULL/INVALIDATED).
3.6 M15 setup identification aligned with H4 bias (exact timestamps/levels recorded).
3.7 M5 confirmation: zone reach, rejection, micro-BOS, setup validity, spread/volatility gates (touch alone ≠ entry).
3.8 MTF orchestration → `AnalysisBundle` with strategy version + config hash.
3.9 Chart annotation output (structured annotation layer; rendering can be simple initially).

**AC**
- Every component is a pure function of `(candles, config, as_of)`; determinism test: run twice + across processes, identical bundle hash.
- Golden-file tests: hand-verified fixtures for BOS, CHoCH, OB lifecycle, H4 bias (incl. Neutral case), M15 setup, M5 confirmation and rejection cases.
- No event references an unclosed candle (asserted programmatically over outputs).
- Strategy definitions identical between backtest and live paths (same config hash enforced).

**TS**
- Unit + golden files per function (spec §12: unit tests for every SMC calculation).
- Property tests (hypothesis): monotonic timestamps, no lookahead (`confirmed_time >= break_time`), OB high/low ordering.
- Negative tests: ranging market → no forced bias; bare zone touch → no entry; invalidated setup → no proposal.

**Gate → Phase 4:** all SMC tests pass; independent reviewer validates ≥1 golden example by hand.

---

## Phase 4 — Risk engine

**Tasks**
4.1 `risk/limits.py`: limit config (0.5%/trade, 2%/day, 2 positions, RR≥1:2, etc.) + persistence of `risk_state`.
4.2 `risk/sizing.py`: contract-spec-based sizing, monetary risk, RR, cost model (spread/commission/slippage/funding/swap).
4.3 `risk/engine.py`: all checks from ARCHITECTURE §8 → `RiskVerdict`; single-use verdicts via input hash.
4.4 Exposure controls: concurrent positions, total exposure, correlated exposure, margin/liquidation distance, session filters, drawdown, consecutive-loss protection, kill switch.
4.5 Architecture test: `risk` imports nothing from smc/decision/mcp/ai.

**AC**
- Every spec §5 check implemented with a dedicated pass and fail test.
- Position size computed only by risk engine; advisory volumes from proposals never reach execution.
- Stale-data, missing-SL, RR-below-minimum, daily-loss-breached, kill-switch cases all BLOCK.
- Verdict replay with changed inputs is rejected (input-hash check).
- No code path lets an AI/MCP input skip or override a blocking check (security test).

**TS**
- Unit: each check; boundary values (exactly at limit vs 1 unit over).
- Table-driven rejection scenarios (spec §12: all rejection/failure scenarios).
- Integration: proposal → verdict → execution-gate refusal for verdict-less orders.
- Security: attempt bypass via MCP arg tampering → still blocked.

**Gate → Phase 5:** risk suite green; risk engine usable by backtester.

---

## Phase 5 — Backtesting

**Tasks**
5.1 Simulation engine: event-loop over closed candles; realistic fills (spread, commission, slippage, partial fills), SL/TP execution, equity/margin simulation, multiple concurrent positions.
5.2 Integrate production `smc` + `decision` + `risk` (no forked logic).
5.3 Guardrails: lookahead assertions, incomplete-candle ban, chronological train/validation/test splits, walk-forward runner, parameter-sensitivity runner.
5.4 Metrics module: full spec §6 metric list, by symbol/timeframe/session/regime/side; baseline comparison; reproducible reports (config, code version, data period, dataset ref).
5.5 Report generation (markdown/JSON + charts) and regression-pinned reference results.

**AC**
- Backtest uses identical engine code as live (shared modules; a test asserts no duplicate strategy logic).
- Lookahead test: mutating future candles does not change past decisions.
- Report contains every required metric and the reproducibility metadata.
- Walk-forward + OOS run executes and produces separated reports; no optimization reported on the same data used as proof.
- Known-fixture scenario (hand-computed trade) reproduces exact P&L including costs.

**TS**
- Unit: fill/cost/equity math; metric formulas against hand calculations.
- Regression: pinned dataset + config → golden metrics (tolerance 0 for deterministic parts).
- Property: fees always reduce PnL vs fee-free run; no trade exists without SL.
- Failure-case documentation task (weaknesses recorded in report).

**Gate → Phase 6:** backtest report reviewed; weaknesses documented.

---

## Phase 6 — Hermes and OpenCode integration

**Tasks**
6.1 MCP servers per ARCHITECTURE §9 (market-data, smc, risk, trade, execution, backtest, forwardtest, journal); register in OpenCode config.
6.2 Hermes skills per spec §9 (nine skills) as thin wrappers over MCP tools.
6.3 Authorization boundaries: approve/live tools gated by mode config + human token; kill switch arming excluded from AI reach; credential redaction everywhere.
6.4 End-to-end wiring: analysis → proposal → risk verdict → approval → (paper) execution → journal.

**AC**
- Each MCP server's tools pass schema validation and return contract types/redacted payloads.
- Security tests: no tool leaks secrets; no tool writes strategy config; risk verdict cannot be forged via MCP; AI "approval" without human token cannot execute.
- Full happy-path demo run in RESEARCH mode: analyze → propose → validate → (simulated) approve → journal entry, all traceable via `audit_log`.
- Determinism preserved: MCP layer adds no computation.

**TS**
- MCP tool contract tests (call each tool, assert shape and redaction).
- Authorization negative tests per tool.
- Integration test for the end-to-end path with mock adapters.
- Prompt-injection style test: malicious tool arguments cannot bypass risk checks.

**Gate → Phase 7:** integration demo recorded; security tests green.

---

## Phase 7 — Forward testing (paper)

**Tasks**
7.1 Live-data loop reusing production engine in `PAPER` mode with simulated fills and realistic costs.
7.2 Record every signal, rejected setup, entry, exit, missed opportunity (journal tables).
7.3 Predicted-vs-actual execution comparison; performance tracking; market-behaviour drift detector.
7.4 Define quantitative exit criteria (min trade count, duration, market coverage, statistical confidence).
7.5 Discrepancy investigation workflow (backtest vs forward) with documented fixes and retest.

**AC**
- Paper session runs continuously (≥ configured duration/coverage) without manual data intervention.
- All required event types recorded and queryable; missed opportunities captured.
- Forward report compares against backtest expectations; deviations beyond threshold trigger the investigation workflow (documented case).
- Exit criteria quantified and met (or explicitly deferred with justification) before Phase 8.

**TS**
- End-to-end paper-trading test on recorded live-ish data (spec §12).
- Data-stale and disconnection drills during paper run.
- Reconciliation test: simulated local vs simulated broker positions match.

**Gate → Phase 8:** forward-test evidence pack complete.

---

## Phase 8 — Live-readiness review

**Tasks**
8.1 Security review: credential handling, MCP authorization, bridge authentication, log redaction, least-privilege API keys (no withdrawal perms), network exposure.
8.2 Recovery verification: restart mid-flight, network loss, partial fills, duplicate-order prevention, reconciliation after crash.
8.3 Risk-limit verification: re-run all Phase 4 rejection scenarios against the assembled system; confirm kill switch.
8.4 Evidence review: backtest + forward artifacts, weaknesses, known failure cases.
8.5 Produce go/no-go assessment document with explicit checklist and required human sign-off.

**AC**
- Security review findings logged; criticals resolved or explicitly accepted by human.
- All recovery drills pass with audit trail intact and no duplicate/lost orders.
- Go/no-go document exists with a clear NO-GO default until human authorization (spec §8, §13).

**TS**
- Crash/restart integration tests; duplicate-submit tests; kill-switch drill.
- Automated security test suite (redaction, authz) rerun.
- Independent rerun of full regression suite.

**Gate → Phase 9:** explicit human authorization recorded.

---

## Phase 9 — Controlled live deployment

**Tasks**
9.1 Enable `LIVE` via explicit config change + human authorization artifact.
9.2 Smallest practical position sizes; human approval on every trade (default).
9.3 Continuous monitoring: execution quality, risk limits, reconciliation, alerts (spec §11).
9.4 Daily/weekly performance and risk reviews; incident log; rollback plan (revert to PAPER) rehearsed.

**AC**
- First live trades: correct SL on every order, risk verdicts verified, broker fills reconciled with local records.
- No trade without approval token; kill switch tested live (small scale).
- Ongoing: alerts fire for the spec §11 event list; notifications never treated as execution confirmation.
- Rollback to PAPER verified as a single documented action.

**TS**
- Live micro-lot verification checks (manual checklist + automated reconciliation assertions).
- Alert-path tests for each notification category.
- Post-session audit: every trade traceable to data, strategy version, decision (spec §14.10).

---

## Cross-cutting rules (all phases)

- Run the full test suite before closing a phase; record pass/fail and outstanding issues in a `PROGRESS.md` (created at Phase 2 start).
- No strategy/config changes without version bump, backtest, forward test, approval (spec §9).
- No phase skips; no live code paths enabled by default.
- Fail safely on missing/stale/inconsistent data (spec §14.12).
