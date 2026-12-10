# ARCHITECTURE — AI-Powered Multi-Market SMC Trading System

Status: Phase 1 deliverable (discovery + architecture). No trading code exists yet.
Source of truth for requirements: `PROJECT_SPEC.md`.

---

## 1. Environment findings (Phase 1 discovery)

| Item | Result |
|---|---|
| OS / arch | Linux 6.12 x86_64, glibc 2.41 |
| Python | 3.14.11 (system `python3`) |
| pandas | Not installed; installable (PyPI serves `pandas 3.1.2` cp314 manylinux wheel) |
| numpy | Not installed; installable (pulled as pandas dependency) |
| sqlite3 | Available via stdlib, SQLite 3.55.0 |
| ccxt | Not installed; `ccxt 4.5.97` is a pure-Python wheel, installable on Py3.14 |
| MetaTrader5 (PyPI) | **Not installable on Linux.** All wheels are `win_amd64` only (verified against PyPI JSON and `pip install --dry-run`, which fails with "no matching distribution"). |
| MCP tooling | OpenCode supports MCP servers (existing `~/.config/opencode/opencode.jsonc` registers a local `caido` server). `node`/`npx`/`npm`/`uv` available for stdio MCP servers; Python `mcp` package `2.3.0` available on PyPI. |
| Notion API | Reachable: `https://api.notion.com/v1/users/me` returns HTTP 401 with a dummy token (endpoint live, auth required). |
| Wine | Not installed; apt candidate `10.0~repack-6` available. |
| Docker | Available at `/usr/bin/docker`. |
| Other | `fastapi 0.166.0`, `pydantic 2.14.1` present in the Hermes portable venv. Project dir currently contains only `PROJECT_SPEC.md`. |

Key implication: Python 3.14 is very new. All dependencies must be pinned and verified against 3.14 wheels during Phase 2 setup; consider a dedicated virtualenv (or `uv`-managed env) with a locked requirements file.

---

## 2. Platform constraints

### 2.1 MT5 on Linux (primary constraint)

Facts:
- The official `MetaTrader5` Python package ships **Windows-only** binaries (`win_amd64`, cp36–cp314). It cannot be installed or imported on Linux.
- The MetaTrader 5 terminal itself is Windows software; MetaQuotes provides a Linux terminal build (Wine-based) and a macOS build, but the Python API package remains Windows-only.

Realistic workarounds (evaluate in this order during Phase 2):

1. **Windows/bridge host (recommended for live trading).**
   Run the MT5 terminal + `MetaTrader5` package on a small Windows VM or a separate Windows machine. Expose it internally via a thin bridge:
   - Option A: a local HTTP/gRPC microservice ("mt5-bridge") on the Windows host wrapping the official Python package; our Linux process calls it through the `MT5Adapter` behind the normal adapter interface.
   - Option B: run our entire MT5-facing component (adapter + bridge client with retry/idempotency) as a subprocess on Windows.
   Security: bridge is authenticated (shared secret/token), bound to a private network interface, never exposes credentials to the AI layer, and is read/write scoped (market data + trading only, no withdrawals — MT5 has none, but enforce least privilege on the account).

2. **Wine on Linux.**
   Run the MT5 terminal under Wine and attempt to run the `MetaTrader5` package in the same Wine Python prefix. Fragile: the package's native extension talks to the terminal via Windows IPC; version coupling with Wine and terminal builds is brittle. Acceptable only as a dev/research fallback, not as the initial live path.

3. **Broker REST API.**
   If the chosen broker offers a REST/web API (e.g., some brokers expose trading APIs independent of MT5), integrate it as a third adapter implementing the same interface. Not guaranteed to exist; keep as an optional adapter.

Decision for the architecture: define **one `BrokerAdapter` interface**; ship `MT5Adapter` (via bridge) as the primary implementation, with a `MockBrokerAdapter`/`PaperBrokerAdapter` for RESEARCH/PAPER modes so all development and testing proceeds on Linux without MT5. The MT5 bridge host is a Phase 2/7 dependency; it must be proven with a connectivity test before any LIVE consideration.

### 2.2 Other constraints

- **Crypto**: CCXT is pure Python and works natively on Linux. Crypto spot/futures go through CCXT adapters only (spec §2: MT5 and exchange-native crypto are separate integrations).
- **No network assumptions at runtime**: Notion and exchange connectivity may be down; SQLite must remain the source of truth and execution must never depend on Notion (spec §10).
- **AI boundary**: AI (Hermes/OpenCode) explains and orchestrates; it must never compute risk values, never fabricate market data, and never override the risk engine (spec §2, §5, §14).

---

## 3. Module boundaries

Proposed repository layout (packages are strictly layered; arrows point at dependencies only):

```
aeigis/
  contracts/          # Pydantic data contracts + enums. Zero business logic. Depends only on pydantic.
  adapters/           # Market connectivity
    base.py           # BrokerAdapter / ExchangeAdapter protocols
    mt5/              # MT5 adapter + bridge client (Windows bridge is a separate deployable)
    ccxt/             # CCXT adapter(s) per exchange class (spot/futures)
    mock/             # Deterministic mock adapter for tests, RESEARCH mode
    paper/            # Paper execution adapter (live data, simulated fills)
  data/               # Ingestion, normalization, validation, freshness, historical store
    validation.py     # Schema + sanity checks (OHLC invariants, timestamp alignment, staleness)
    store.py          # SQLite access layer (only module that writes DB, besides journal)
  smc/                # Deterministic SMC engine (pure functions over normalized candles)
    swings.py         # Swing high/low detection (configurable)
    structure.py      # BOS / CHoCH / trend / range
    order_blocks.py   # OB identification + lifecycle (fresh/partial/full/invalidated)
    liquidity.py      # Liquidity pools, premium/discount, FVG
    mtf.py            # H4 bias -> M15 setup -> M5 confirmation orchestration
    config.py         # Versioned SMC strategy config (frozen dataclass/pydantic)
  decision/           # Trade state machine (explicit transitions, logging)
  risk/               # Independent risk engine — no imports from smc/decision/ai
    engine.py         # validate(proposal, account, market) -> RiskVerdict
    limits.py         # Limits config + daily/weekly/drawdown/consecutive-loss tracking
    sizing.py         # Position sizing from actual symbol specs
  execution/          # Order routing, idempotency, reconciliation, kill switch
  backtest/           # Historical simulation engine + metrics + reports
  forwardtest/        # Paper trading loop reusing production smc/risk/decision
  journal/            # SQLite journal writes + Notion sync (Notion optional/failure-tolerant)
  reporting/          # Metrics, weekly/monthly reports, chart annotations
  mcp/                # MCP server entrypoints (thin wrappers over the modules above)
  notify/             # Alerts/notifications (never an execution confirmation)
  cli/                # Local operator CLI (run analysis, backtest, paper, status)
```

Dependency rules (enforced by tests/lint in later phases):
- `contracts` is imported by everything; imports nothing internal.
- `smc`, `risk`, `decision` are pure/deterministic: **no** I/O, no network, no clock reads (time is passed in), no DB access.
- `risk` must not import from `smc`, `decision`, `mcp`, or any AI-facing module.
- `mcp` and `cli` are adapters on top of application services; they contain no business logic.
- Only `data/store` and `journal` touch SQLite.
- Only `adapters/*` touch network endpoints for market connectivity.

---

## 4. Normalized data contracts

All contracts live in `contracts/` as Pydantic models with strict types. Timestamps are timezone-aware UTC `datetime`; prices/quantities are `Decimal` in contracts where exactness matters (orders, risk) and `float` is accepted only inside the analytics engine after an explicit conversion boundary.

### 4.1 Market data

```
Candle
  symbol: str                 # internal unified symbol, e.g. "EUR/USD", "BTC/USDT:USDT"
  venue: VenueEnum            # MT5 | CCXT
  timeframe: TimeframeEnum    # M1, M5, M15, H1, H4, D1 (fixed enum)
  open_time: datetime         # UTC, candle start, aligned to venue anchor
  open, high, low, close: Decimal
  volume: float
  is_closed: bool             # false for the live forming candle
  tick_volume: int | None     # MT5-specific, preserved
  real_volume: float | None

Ticker
  symbol, venue, bid, ask, last: ..., timestamp: datetime

SymbolSpec                    # verified per spec §2 (verify before any sizing)
  symbol, venue, base_asset, quote_asset
  contract_size: Decimal      # units per lot/contract
  tick_size: Decimal
  tick_value: Decimal         # in account currency
  currency: str               # account currency
  min_volume, max_volume, volume_step: Decimal
  leverage: Decimal | None
  spread_typical: Decimal | None
  commission_per_lot: Decimal | None
  swap_long, swap_short: Decimal | None
  funding_interval_hours: int | None
  is_futures: bool
  specs_verified_at: datetime

AccountSnapshot
  account_id, currency, equity, balance, margin_used, free_margin: ...
  open_positions: list[Position], open_orders: list[Order]
  leverage: Decimal, timestamp: datetime

Position
  position_id, symbol, venue, side (LONG/SHORT), volume: ...
  entry_price, current_sl, current_tp: Decimal | None
  open_time, swap_accrued, unrealized_pnl: ...
  magic/comment tags for idempotency correlation

Order
  order_id, client_order_id (idempotency key), symbol, side, type (MARKET/LIMIT/STOP)
  requested_volume, filled_volume, status (PENDING/ACCEPTED/PARTIAL/FILLED/REJECTED/CANCELLED)
  submitted_at, updated_at, broker_status_raw: str
```

### 4.2 Analysis output contracts (SMC → decision → risk)

```
SwingPoint        symbol, timeframe, index, price, time, kind(HIGH/LOW), strength
StructureEvent    kind(BOS/CHoCH), direction, break_time, reference_swing,
                  confirmed_time, timeframe     # confirmed only on closed candles
OrderBlock        ob_id, timeframe, direction, high, low, origin_bos_event_id,
                  formed_time, status(FRESH/PARTIALLY_MITIGATED/FULLY_MITIGATED/INVALIDATED),
                  mitigation_times: list[datetime], displacement_ref
BiasResult        timeframe=H4, bias (BULLISH/BEARISH/NEUTRAL), reasons: list[str],
                  structure_snapshot_ref, computed_at
SetupCandidate    setup_id, bias_ref, bos_ref, ob_ref, liquidity_refs, fvg_refs,
                  valid_until, status, created_at     # M15 setup
Confirmation      setup_id, reached_zone: bool, rejection_ok: bool,
                  micro_bos_ref | None, spread_ok: bool, volatility_ok: bool,
                  setup_still_valid: bool, evaluated_at  # M5 confirmation
AnalysisBundle    symbol, strategy_version, config_hash, candles_ref,
                  bias, setup, confirmation, engine_version, generated_at
                  # fully traceable to candle IDs + config hash (spec §14.10)
```

### 4.3 Trade proposal & risk contracts

```
TradeProposal
  proposal_id, created_at, mode (RESEARCH/PAPER/LIVE)
  symbol, venue, side, strategy_version, analysis_bundle_ref
  entry_price, stop_loss, take_profit, expected_risk_reward
  sizing_hint_volume: Decimal | None   # advisory only; risk engine computes the authoritative size
  rationale: list[str]
  risk_checks: list[RiskCheck]         # filled by risk engine

RiskCheck
  check_id, name, passed: bool, detail: str, severity (BLOCK/WARN)

RiskVerdict
  proposal_id, approved: bool
  final_volume: Decimal | None         # authoritative, computed by risk engine
  monetary_risk: Decimal | None
  rr_ratio: Decimal | None
  failed_blocks: list[RiskCheck], warnings: list[RiskCheck]
  limits_snapshot: dict                # limits in force at decision time

ExecutionReceipt
  proposal_id, client_order_id, venue_order_id, status, filled_volume,
  avg_fill_price, costs (commission/spread/slippage est. + actual), verified_at,
  reconciliation_status
```

---

## 5. Adapter layer: MT5 vs CCXT

### 5.1 Common interface

Both adapters implement the same protocol so upper layers never branch on venue:

```
MarketDataPort:   get_candles(symbol, timeframe, count|range) -> list[Candle]
                  get_ticker(symbol) -> Ticker
                  get_symbol_spec(symbol) -> SymbolSpec
                  subscribe?(...)  # optional; polling is the baseline
AccountPort:      get_account() -> AccountSnapshot
                  get_positions() -> list[Position]
ExecutionPort:    submit_order(order_request) -> ExecutionReceipt
                  modify_sl_tp(order_id, sl, tp) -> ExecutionReceipt
                  close_position(order_id) -> ExecutionReceipt
```

### 5.2 MT5Adapter

- Talks to the **mt5-bridge** (Windows host, §2.1) over authenticated HTTP/gRPC; on Linux dev machines, points at `MockBrokerAdapter` or is disabled.
- Maps MT5 specifics: `magic` number for strategy tagging, `comment` for idempotency (`client_order_id`), tick_volume vs real_volume, dealing-mode (instant vs market) for fill realism, symbol `TRADE_TICK_VALUE`/`TICK_SIZE`/`VOLUME_MIN` etc. into `SymbolSpec`.
- MT5 `copy_rates_range` returns broker-time bars; adapter normalizes to UTC `open_time` and sets `is_closed` correctly (last bar excluded from confirmations until closed).
- Handles MT5 error codes explicitly (`TRADE_RETCODE_*`), including rejections, requotes, and invalid stops.

### 5.3 CCXTAdapter

- One adapter class parameterized per exchange class (spot vs futures) via a small config; unified CCXT symbols mapped to internal unified symbols.
- Normalizes OHLCV (ms epoch → UTC datetime), ticker, and fills; fetches `load_markets()` specs (contract size, limits, fees, funding intervals) into `SymbolSpec`.
- Futures specifics: leverage/margin mode, funding rate accrual, liquidation distance inputs for risk checks.
- Rate limiting and retry handled inside the adapter with jittered backoff; never silently drops data (raises typed `DataUnavailableError`).

### 5.4 Boundary rule

`adapters` return only `contracts` types. No SMC or risk logic inside adapters. Adapters are the only place venue quirks exist, and each has a contract-level integration test suite (Phase 2) plus a mock-driven CI suite that runs without network.

---

## 6. Deterministic SMC engine design

Design principles (spec §3, §14):

1. **Pure functions**: `f(candles, config, as_of) -> events`. No global state, no wall-clock reads, no randomness. Same input + config ⇒ byte-identical output (property-tested).
2. **Closed candles only**: all structural events require `is_closed=True` candles. The live forming candle can be used for *zone-touch evaluation* (M5 retest detection) but never to confirm BOS/CHoCH or create new OBs.
3. **No repainting**: events are appended-only with `confirmed_time`; historical event rows are never mutated except OB lifecycle status transitions, which are computed forward-only from later candles.
4. **Versioned config**: `SMCConfig` is a frozen, hashable Pydantic model (swing lookback, OB definition variant, mitigation rules, displacement thresholds, FVG rules, session filters). `config_hash` is embedded in every `AnalysisBundle` and journal row. Backtest and live must use the same hash unless a strategy version bump is explicitly approved (spec §3, §9).

Pipeline (per symbol):

```
raw closed candles
  -> swings.py          (configurable fractal/swing detection; produces SwingPoints)
  -> structure.py       (BOS/CHoCH from swing sequence; trend/range classification)
  -> liquidity.py       (liquidity pools, premium/discount zones, FVGs)
  -> order_blocks.py    (last opposing candle before displacement causing BOS;
                         lifecycle: FRESH -> PARTIAL -> FULL -> INVALIDATED;
                         records originating StructureEvent)
  -> mtf.py             (H4 BiasResult -> M15 SetupCandidate aligned with bias
                         -> M5 Confirmation on zone touch)
  -> AnalysisBundle
```

Multi-timeframe rules:
- H4 bias is computed on H4 closed candles only; returns NEUTRAL when structure is unclear (never forced).
- M15 setup requires BOS aligned with H4 bias; records exact candle timestamps/levels used.
- M5 confirmation evaluates zone reach + rejection/reaction + micro-BOS + setup validity + spread/volatility gates. A bare touch is explicitly insufficient (spec §3).

Engine is independently testable: golden-file tests per function with hand-constructed candle fixtures; cross-checks that no event references an unclosed candle; determinism test (run twice, compare hashes).

---

## 7. Trade decision engine (state machine)

Explicit state machine (spec §4) living in `decision/`, driven by events from SMC engine, risk engine, and execution layer:

States: `BIAS_ESTABLISHED → BOS_CONFIRMED → ORDER_BLOCK_IDENTIFIED → WAITING_FOR_RETEST → RETEST_DETECTED → WAITING_FOR_M5_CONFIRMATION → RISK_VALIDATION → TRADE_PROPOSED → APPROVED|REJECTED → EXECUTED → TRADE_MONITORING → TRADE_CLOSED → TRADE_REVIEWED`

Additional states: `TIMED_OUT`, `INVALIDATED`, `CANCELLED`, `ERROR`.

Rules:
- Every transition has a named condition, an actor (engine/risk/human/system), and is appended to an audit log table (`decision_transitions`).
- The machine is a pure reducer: `(state, event) -> (new_state, effects)`; effects (e.g., "call risk engine") are executed by the application layer.
- NO TRADE is a first-class terminal outcome; no transition may be forced to satisfy frequency targets.
- Approval in LIVE mode is a human-sourced event only (MCP tool gated by config + authorization token).

---

## 8. Isolated risk engine

Location: `risk/`. Hard constraints:

- **No LLM involvement**: position size, SL/TP validation, and exposure are computed only here. AI may *read* `RiskVerdict` to explain it, never write it.
- **No imports** from `smc`, `decision`, `mcp`, `notify`, or any AI module (enforced by an architecture test).
- Deterministic and side-effect free except limit-state counters (daily loss, consecutive losses) which are persisted via an injected `LimitStateStore` interface (SQLite-backed), never in-memory only.

Inputs: `TradeProposal` (entry/SL/TP/symbol/side), `SymbolSpec`, `AccountSnapshot`, `LimitConfig`, `MarketSnapshot` (for staleness/spread checks), `LimitState`.

Checks (spec §5), each producing a `RiskCheck`:
- Mandatory SL present and on the correct side; SL distance ≥ broker min stop level; RR ≥ configured minimum (default 1:2).
- Position sizing from actual contract specs and tick value; monetary risk ≤ 0.5% equity (configurable).
- Daily loss ≤ 2%, weekly loss limit, drawdown monitoring, consecutive-loss protection.
- Max concurrent positions (2), max total exposure, correlated-position exposure (correlation map configurable per symbol group).
- Spread/commission/slippage/funding cost model applied; margin check + liquidation distance for leveraged products.
- Data freshness gate: stale/incomplete market data ⇒ reject (spec §5, §14.12).
- Session filters (trading-session windows).
- Kill switch flag (global, persisted) ⇒ reject everything.

Output: `RiskVerdict` with authoritative `final_volume`. Execution layer refuses to submit any order whose proposal lacks an `approved=True` verdict with matching `proposal_id` and unchanged input hash (re-validation at submit time; verdicts are single-use).

---

## 9. MCP interface boundaries

Modular MCP servers (Python `mcp` package or Node where preferred), registered in OpenCode config. Each server exposes tools that are thin wrappers over application services:

| MCP server | Example tools | Notes |
|---|---|---|
| `aeigis-market-data` | `get_candles`, `get_ticker`, `get_symbol_spec`, `get_freshness_status` | Read-only |
| `aeigis-smc` | `analyze_symbol`, `get_bias`, `find_setups`, `explain_bundle` | Read-only; returns `AnalysisBundle` + human explanation |
| `aeigis-risk` | `validate_proposal`, `get_limits_status`, `get_exposure` | Read-only; verdict computed by risk engine only |
| `aeigis-trade` | `propose_trade`, `list_proposals`, `approve_proposal`, `reject_proposal`, `cancel_proposal` | `approve` requires LIVE/PAPER mode config + human auth token; never callable by automated AI loops without explicit human step |
| `aeigis-execution` | `get_order_status`, `get_positions`, `trigger_kill_switch` | Kill switch is one-way (arming only via config/CLI, not AI) |
| `aeigis-backtest` | `run_backtest`, `get_report`, `compare_versions` | Long-running: returns job id; results stored in SQLite |
| `aeigis-forwardtest` | `start_paper_session`, `get_paper_performance`, `list_missed_setups` | |
| `aeigis-journal` | `record_analysis`, `record_decision`, `get_trade`, `sync_to_notion` | Notion sync is explicit and optional |

Security boundaries:
- No tool ever returns API keys, tokens, bridge secrets, or raw credentials (contracts redact; tests assert this).
- No tool writes strategy config (strategy changes go through versioning workflow, spec §9).
- MCP servers run with least privilege: read tools vs write tools separated; execution server requires mode config `LIVE` enabled *and* human approval events.
- AI-generated inputs to `propose_trade` are validated against schema; risk engine re-validates independently (defense in depth — an AI "approval" alone can never place an order).

---

## 10. Storage schema outline (SQLite, source of truth)

WAL mode, foreign keys on, UTC timestamps (ISO-8601 text), one file per environment (`aeigis_research.db`, `aeigis_paper.db`, `aeigis_live.db`).

```
-- Market data
symbols(venue, symbol, ...verified fields, specs_verified_at)
candles(id, symbol, timeframe, open_time, ohlc..., volume, is_closed,
        UNIQUE(symbol, timeframe, open_time))
tickers(id, symbol, bid, ask, last, ts)

-- Analysis (append-only, traceable)
strategy_versions(version, config_json, config_hash, created_at, approved_by)
smc_swings(id, symbol, timeframe, idx, price, time, kind, strength, bundle_id)
structure_events(id, symbol, timeframe, kind, direction, break_time, ref_swing_id,
                 confirmed_time, bundle_id)
order_blocks(id, symbol, timeframe, direction, high, low, origin_event_id,
             formed_time, status, updated_time, bundle_id)
analysis_bundles(id, symbol, generated_at, strategy_version, config_hash,
                 bias, setup_json, confirmation_json, candles_ref)

-- Decisions & proposals
trade_proposals(id, created_at, mode, symbol, side, entry, sl, tp, rr,
                bundle_id, rationale_json, status, expires_at)
risk_checks(proposal_id, check_id, name, passed, detail, severity)
risk_verdicts(proposal_id, approved, final_volume, monetary_risk, limits_json,
              decided_at, input_hash)          -- single-use via input_hash re-check
decision_transitions(id, ts, proposal_id, from_state, to_state, condition,
                     actor, payload_json)

-- Execution
orders(id, client_order_id UNIQUE, proposal_id, venue, symbol, side, type,
       requested_volume, filled_volume, status, submitted_at, updated_at,
       broker_raw_json)
fills(id, order_id, price, volume, ts, commission, slippage)
reconciliations(id, ts, source, local_positions_json, broker_positions_json,
                drift_json, resolution)

-- Risk state
limit_config(id, effective_from, config_json, active)
risk_state(day, equity_start, realized_pnl_day, realized_pnl_week,
           consecutive_losses, drawdown_peak_equity, kill_switch)
positions_history(id, proposal_id, symbol, side, volume, entry, exit, exit_ts,
                  pnl, r_multiple, costs_json, strategy_version, mode,
                  outcome, reviewed_at)

-- Journal & reporting (spec §10 fields)
journal_entries(id, ts, proposal_id/trade_id, instrument, market_type, h4_bias,
                m15_bos_json, ob_high, ob_low, ob_status, m5_confirmation,
                entry, sl, tp, volume, risk_pct, rr, costs_json, outcome,
                r_multiple, screenshots_json, reason, strategy_version,
                classification, notion_synced_at NULL)
reports(id, period_type, period_start, period_end, metrics_json, created_at)

-- Ops
audit_log(id, ts, actor, action, entity, payload_json)
mcp_tool_calls(id, ts, server, tool, args_redacted_json, result_status)
```

Indexes: `candles(symbol, timeframe, open_time)`, `structure_events(symbol, timeframe, confirmed_time)`, `orders(client_order_id)`, `journal_entries(ts)`.

Notion sync (`journal/`): pushes selected journal/report rows to Notion databases via API; failures are retried and recorded (`notion_synced_at` stays NULL); **never blocks trading or local journaling** (spec §10).

---

## 11. Operating modes & execution safety

Modes (spec §8): `RESEARCH` (default; analysis + backtest only) → `PAPER` (live data, simulated fills) → `LIVE` (real orders). Mode is a persisted config requiring explicit human change to escalate; LIVE additionally requires the Phase 8 go/no-go sign-off.

Execution safeguards: client-order-id idempotency, duplicate-order prevention keyed on `(proposal_id)`, broker-side fill verification, local-vs-broker position reconciliation on a schedule and after reconnects, typed handling of rejected/partial/delayed orders, safe shutdown (drain or cancel pending orders per policy), network-failure recovery with backoff, emergency kill switch persisted in `risk_state`.

---

## 12. Testing strategy (cross-cutting)

- Unit: every SMC calculation, every risk check, state-machine transitions, sizing math (spec §12 list).
- Contract tests: each adapter against recorded/mocked venue responses, including malformed/missing data and timestamp alignment.
- Determinism: golden datasets must produce identical `AnalysisBundle` hashes across runs and machines.
- Integration: MT5 bridge (against a Windows staging host when available), CCXT against recorded cassettes (no live network in CI).
- Security: credential redaction in logs/MCP outputs, authorization boundaries for approve/live tools.
- Regression: pinned backtest result sets; any metric drift beyond tolerance fails the build.
- Coverage report generated per phase; untested areas documented (never claim tested without a passing run).

---

## 13. Open questions / risks to resolve in later phases

1. MT5 bridge host availability and broker choice (affects Phase 2/7); Wine path is a fallback only.
2. Python 3.14 wheel compatibility for the full dependency set (pandas 3.x API differences vs older code samples) — pin and verify in Phase 2.
3. Correlation model for exposure checks needs a defensible, deterministic definition.
4. Notion workspace schema (databases/properties) to be designed with the journaling phase.
5. Forward-test statistical confidence thresholds (spec §7) to be quantified before Phase 7 exit.
