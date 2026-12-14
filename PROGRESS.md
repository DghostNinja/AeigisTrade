# PROGRESS — Aeigis trading system

Phase gate status per `IMPLEMENTATION_PLAN.md`. Updated as phases close.

## Phase 1 — Discovery and architecture: DONE

- `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS.md` produced.
- Zero trading code before Phase 2 (as required).

## Phase 2 — Market data infrastructure: DONE (pending OANDA live verification)

Scope per D1: OANDA + CCXT only; MT5 deferred. Data infrastructure only —
no SMC engine, risk engine, execution, backtesting, or UI.

**Delivered**
- Scaffolding: `.venv` on CPython 3.14.11 (uv), `pyproject.toml` with exact
  pins, `requirements.txt` lockfile, src-layout `aeigis/` package, git repo.
- Contracts (`aeigis/contracts/`): `Candle`, `Ticker`, `SymbolSpec`,
  `AccountSnapshot`, `Position`, `Order`, `Timeframe`/`Venue`/`Side`/
  `OrderType`/`OrderStatus` enums; all timestamps aware-UTC (naive rejected).
- Adapters behind `MarketDataAdapter` / `AccountDataAdapter` protocols:
  `OandaAdapter` (v20 REST: candles/pricing/instrument/summary/openTrades/
  openOrders) and `CcxtAdapter` (exchange-agnostic OHLCV/ticker/specs,
  injectable exchange for offline tests). Jittered exponential backoff retry.
  Spec derivation verified: CCXT `tick_value = tick_size * contract_size`
  (quote currency), OANDA `volume_step = 10**-tradeUnitsPrecision`.
- SQLite store (`aeigis/data/store.py`): schema (symbols, candles, tickers,
  data_quality), WAL, idempotent upserts (closed-flag monotonic), query
  helpers. SQLite = source of truth.
- Validation (`data/validation.py`): UTC + timeframe alignment, OHLC
  invariants, ordering/duplicates/gaps, closed-flag honesty, `closed_only()`.
- Freshness (`data/freshness.py`): staleness vs closed-candle age, gap flag,
  NO_DATA when no usable closed candle, forming candle never counts as
  closed, `assert_fresh()` gate for later phases.
- Config (`aeigis/config/settings.py`): env/.env only, secrets `repr=False`,
  `redacted()` for logging; `.env.example` + `.gitignore` (.env/.venv/*.sqlite).

**Test results (2026-12-10, Python 3.14.11)**
- `pytest tests`: **141 passed, 5 skipped** (OANDA live tests skip cleanly
  without `OANDA_API_TOKEN`/`OANDA_ACCOUNT_ID`).
- Coverage: **92%** (`--cov=aeigis`, branch coverage; report in
  `coverage.xml` / terminal).
- Integration: live public BTC/USDT OHLCV + ticker + spec via CCXT against
  Binance (no keys) — real network, passing.

**Outstanding / needs human action**
- Live OANDA verification requires a practice-account token + account id in
  `.env` (see `.env.example`); then rerun `pytest tests/integration -m oanda`.
- MT5 path (D1): deferred; adapter interface already venue-agnostic.

**Known Python 3.14 notes**
- All pinned deps install and import cleanly on CPython 3.14.11
  (pandas 3.1.2, numpy 2.5.5, ccxt 4.5.97, pydantic 2.14.4, pytest 9.2.0).
- ccxt 4.5.97 has **no `RateLimitError`** (use `RateLimitExceeded`); adapter
  handles this. No other 3.14 blockers found.

## Phase 3 — Deterministic SMC engine: DONE

**Delivered** (`src/aeigis/smc/`)
- `config.py`: frozen `SMCConfig` with SHA-256 `config_hash` covering swing
  lookback, OB definition, displacement threshold, mitigation rule, timeframe
  set and all gates.
- `swings.py` / `structure.py`: configurable-lookback swings, BOS/CHoCH,
  trend-vs-range classification. A pivot is exposed only once its right-side
  bars have closed; `confirmed_time` is the close of the confirming bar.
- `liquidity.py`: premium/discount equilibrium, buy/sell-side liquidity pools,
  fair value gaps with fill tracking.
- `bias.py`: H4 Bullish/Bearish/Neutral (never forced), with premium/discount
  and liquidity context and explicit reasons.
- `order_blocks.py`: last-opposing-candle OB from the displacement leg that
  caused a BOS/CHoCH; records origin event; lifecycle
  FRESH -> PARTIALLY_MITIGATED -> FULLY_MITIGATED -> INVALIDATED, forward-only.
- `setup.py`: M15 setup aligned to H4 bias, with OB bounds, freshness, FVG and
  liquidity notes and exact timestamps/prices.
- `confirmation.py`: M5 zone reach + rejection/reaction + optional micro-BOS,
  setup revalidation, spread/volatility gates. A bare touch is never an entry.
- `mtf.py`: H4 -> M15 -> M5 coordinator + conflict flags; `AnalysisBundle`.
- `annotations.py`: structured BOS/OB/zone annotations; PNG rendering only via
  a guarded, lazy matplotlib import (`OptionalDependencyError` when absent).
- `serialization.py`: canonical JSON + stable hashing for determinism/golden
  tests.

**Anti-lookahead:** every entry point filters with `closed_candles(candles,
as_of)`, dropping the live candle and any bar whose close is after `as_of`
regardless of `is_closed`. Swings are absent until right-side bars close.
Structure events require a close beyond an already-confirmed swing. OBs only
form on BOS/CHoCH confirmation and their lifecycle is computed only from later
closed candles. No clock reads, randomness, network, or I/O in the engine.

**Test results (2026-12-10, Python 3.14.11)**
- Full suite: **198 passed, 5 skipped** (OANDA live tests still require
  credentials), including all Phase 2 tests.
- SMC coverage: **93%** (`--cov=aeigis.smc`, branch coverage). Matplotlib
  rendering lines remain unexercised because matplotlib is deliberately not
  installed; the import guard is tested.
- Golden test: hand-built fixtures + fixed config reproduce byte-identical
  serialized `AnalysisBundle` in-process and across subprocesses.
- Determinism/property tests use plain pytest only (no hypothesis).

**Not in Phase 3:** risk, execution, backtesting, UI (unchanged scope).

## Phase 4 — Independent risk engine: DONE

**Delivered** (`src/aeigis/risk/`)
- `config.py`: frozen, SHA-256 `config_hash`ed `RiskConfig` with validated spec
  defaults (0.5% risk/trade, 2% daily, 5% weekly, 2 concurrent, R:R >= 2,
  mandatory SL, no averaging-down/martingale/post-loss size increase, stale
  data age 60s, exposure/drawdown/correlation/session/margin limits). Invalid
  or inconsistent configurations raise `ValidationError`.
- `models.py`: explicit `RiskRequest` inputs (equity/balance, `SymbolSpec`,
  direction/entry/SL/TP, open positions, daily/weekly realized P&L, recent
  outcomes, previous volume, costs, session/data timestamps, kill switch) and
  structured `RiskDecision` output with every number and per-check result.
- `sizing.py` math is in `engine.py`: contract-spec position sizing
  (`tick_value/tick_size` monetary conversion), spread/slippage/commission cost
  model, step-floor/min/max volume handling, never exceeding the risk budget.
- `engine.py`: single pure `evaluate()`/`decide()` covering kill switch, spec
  match, freshness/completeness, session, SL/TP side rules, effective R:R,
  sizing limits, exposure, concurrency, correlation, averaging-down, loss
  streak, post-loss/martingale guards, daily/weekly loss, drawdown, margin and
  liquidation distance. No LLM, no SMC import, no clock/network/randomness.
- `hashing.py`: canonical JSON + stable hashing for config, input and golden
  determinism (independent of `smc.serialization`).

**Test results (2026-12-10, Python 3.14.11)**
- Full suite: **297 passed, 5 skipped** (OANDA live tests still need creds).
- Risk package coverage: **98%** branch coverage.
- Every rejection path has a dedicated test (limits, wrong-side SL/TP, R:R,
  stale/incomplete data, kill switch, margin, liquidation distance,
  correlation, consecutive losses, sizing min/max/step edges) plus an approve
  happy path. Determinism/golden tests use plain pytest; no hypothesis or
  matplotlib required.

**Not in Phase 4:** execution, backtesting, UI (unchanged scope).

## Phase 5 — Backtesting: DONE

**Delivered** (`src/aeigis/backtest/`)
- `engine.py`: chronological M5-close loop that calls the *production*
  `smc.mtf.analyze` (closed-candle gate) and *production* `risk.evaluate`;
  execution is simulated only for approved proposals. Multi-symbol account
  state (balance/equity/floating P&L) and concurrency/exposure limits are fed
  to the risk engine at every proposal.
- `execution.py`: deterministic fill model — half-spread + one-sided slippage
  on every fill, per-lot per-side commission, SL/TP intrabar high/low
  resolution, configurable SL/TP tie-break (default `SL_FIRST`), worse gap
  fills through stops (no gap credit through targets), optional partial fills.
- `proposals.py`: maps confirmed SMC setups to entry/SL/TP (M15 order block,
  configurable reward multiple); no SMC logic duplicated.
- `market.py`: immutable validated H4/M15/M5 dataset (closed candles only,
  ordered, deduplicated), slicing and merging.
- `splits.py`: chronological train/validation/test split, rolling walk-forward
  windows, deterministic parameter-sensitivity runner (selection on train or
  validation only; test is evaluation-only).
- `metrics.py`: total trades, win rate, profit factor, net P&L, max drawdown,
  avg R, expectancy, avg win/loss, consecutive wins/losses, recovery factor,
  per-trade Sharpe/Sortino, cost totals, and breakdowns by symbol/timeframe/
  session/regime/side plus a long-only buy-and-hold baseline.
- `regime.py`: coarse UTC session tags and H4-trend regime tags.
- `report.py`: deterministic JSON + Markdown with engine/code/git version,
  config/SMC/risk hashes, data period and dataset reference. No images.

**Anti-lookahead:** tests truncate future candles and inject extreme future
prices; decisions up to the cutoff are identical. The engine only uses the
SMC coordinator's closed-candle boundary.

**Test results (2026-12-10, Python 3.14.11)**
- Full suite: **345 passed, 5 skipped** (OANDA live tests still need creds).
- Backtest package coverage: **88%** branch coverage.
- Hand-computed fixtures cover win, loss, SL, TP, costs, gap fills,
  risk-rejection (no fill), concurrency limits, partial fills, split/walk-
  forward boundaries, metric math, determinism and a golden report hash.
- `BACKTEST_NOTES.md` documents fill assumptions, splits without warm-up,
  missing funding/swap/latency, forced end-of-data liquidation, metric
  interpretation and other failure cases.

**Not in Phase 5:** live execution, forward testing, UI (unchanged scope).

## Phase 6 — Hermes and OpenCode integration: DONE

**Delivered** (`src/aeigis/mcp/`)
- Pinned official MCP Python SDK `mcp==2.3.0` + `mcp-types==2.3.0`; verified
  import on CPython 3.14.11. Runnable stdio entry point: `python -m aeigis.mcp`
  (or console script `aeigis-mcp`).
- Tool contract (`tools.py`) is a thin callable layer over the *unchanged*
  Phase 2–5 engines: `market_data_get` (closed candles + freshness),
  `smc_analyze` (`smc.mtf.analyze` bundle), `risk_evaluate`
  (`risk.engine.evaluate` decision), `backtest_run`
  (`backtest.run_backtest` + metrics/report). No engine logic is re-implemented.
- Validated input schemas (`schemas.py`) with `extra="forbid"`. The risk tool
  has no fields for risk limits, kill switch, approval or verdict overrides.
- No-bypass controls: `risk_evaluate` is the sole approval authority; the kill
  switch is server-owned via `AEIGIS_KILL_SWITCH`; a REJECTED verdict cannot be
  flipped by any parameter; `smc_analyze`/`backtest_run` pin strategy/risk
  config and reject risk/strategy overrides.
- Nine Hermes skills under `hermes-skills/<name>/SKILL.md` with valid
  frontmatter; unbuilt journal/forward-test/live capabilities marked TODO with
  no fabrication.
- `INTEGRATION.md`: OpenCode/Hermes stdio config snippet, environment, tool
  contract, security invariants, skill install notes and example payloads.

**Test results (2026-12-10, Python 3.14.11)**
- Full suite: **375 passed, 5 skipped** (OANDA live tests still need creds).
- MCP package coverage: **91%** line/branch (the `__main__` entry point is
  exercised by the subprocess smoke test, which coverage does not trace).
- Overall repo coverage: **91%**.
- New tests: tool-contract happy/error paths against real engines; subprocess
  stdio list/call smoke test; no-bypass/security tests; skill frontmatter and
  TODO validation.
- matplotlib and hypothesis remain unnecessary.

**Not in Phase 6:** live execution, forward testing, journal/Notion, UI.

## Phase 9 — Credential-independent P0 hardening (branch `phase9/p0-state-alerts-audit`)

### P0-4 / P0-5 / P0-6: durable risk state, alerts, journal audit — DONE

- `riskstate/`: SQLite `risk_state`, open-position snapshot, session counters,
  append-only one-way kill switch, and server-hydrated `RiskRequest` inputs.
- `notify/`: typed alerts and pluggable channels; alerts can never be execution
  confirmations (frozen `is_execution_confirmation=False`).
- `journal/`: SQLite journal/decision trace and append-only hash-chained audit;
  optional Notion sync is non-blocking.
- Tests: `tests/unit/test_riskstate.py`, `test_notify.py`, `test_journal.py`.

### P0-2: human authorization + LIVE mode + per-trade approval — DONE (credential-free)

- `modes/`: explicit `RESEARCH` / `PAPER` / `LIVE` modes. `LIVE` is off by
  default and requires both `ModeConfig(live_enabled=True)` and a recorded
  human authorization. Transitions persist to `riskstate.mode_events` and the
  journal hash-chained audit.
- `approval/`: risk-approved proposals enter `PENDING_APPROVAL`; a human must
  approve or reject with actor + timestamp. Risk-rejected proposals are stored
  as `RISK_REJECTED` and can never be approved. No auto-approval path exists.
  Approval/rejection is idempotent and emits `APPROVAL_REQUIRED` /
  `TRADE_APPROVED` / `TRADE_REJECTED` alerts.
- Execution is only reachable from `APPROVED` (`assert_executable`); LIVE order
  submission additionally requires a persisted LIVE mode and a reconciled
  broker state.
- Tests: `tests/unit/test_modes.py`, `test_approval.py`.

### P0-3: order idempotency, duplicate prevention, reconciliation — DONE (credential-free)

- `execution/`: deterministic client-order ids, SQLite `orders` / `order_fills`
  / append-only `order_events` and `reconciliations`; states
  `NEW`/`SUBMITTED`/`PARTIAL`/`FILLED`/`REJECTED`/`CANCELED`.
- Abstract `ExecutionPort` / `BrokerPort`; configurable deterministic
  `FakeBroker` simulates rejects, partial fills, delays, and network faults
  before/after acceptance. No network or credentials are used.
- Duplicate submit returns the existing order and never calls the broker twice.
  Ambiguous network failures stay `SUBMITTED` and `recover_in_flight()` adopts
  broker state or safely resubmits the same client id.
- Reconciliation compares local open orders and positions to a broker snapshot,
  reports drift, records history, and refuses execution on unreconciled state.
- Tests: `tests/unit/test_execution.py`, `test_reconciliation.py`, including
  restart-mid-flight and duplicate-submit audits.

**Test results (branch commit):** full suite **519 passed, 5 skipped** (skips are
live OANDA tests with no credentials). Overall coverage **92%**; new
modes/approval/execution packages ≈ **88%** combined.

**Not done:** P0-1 real execution/broker adapter (needs demo credentials), and
P0-7 drills against a real broker. The FakeBroker proves the execution-path
logic only.

---

## Phase 9 — P0-1 Deriv broker adapter (branch `phase9/p0-deriv-adapter`)

### D4: first real adapter against the NEW Deriv API — DONE (demo-verified)

- Replaced the dead classic endpoint with the new API
  (`https://api.derivws.com` + OTP-authenticated WebSockets).
- `adapters/deriv/`: `DerivAdapter` (forex + crypto candles, ticker, symbol
  specs, account/positions) and `DerivBroker` (`submit` / `cancel` / `status`
  / `fills` / `snapshot`) implementing `ExecutionPort` / `BrokerPort`.
- Demo account discovery via `GET /trading/v1/options/accounts`; OTP via
  `POST .../accounts/{id}/otp`; trading via `proposal` -> `buy` ->
  `proposal_open_contract` / `portfolio` -> `cancel` or `sell`.
- Credentials load from `DERIV_API_TOKEN` / `DERIV_APP_ID`; token and OTP URLs
  never appear in logs, reprs or exception messages. Demo-only by default.
- Read-only live verification: 5/5 Deriv integration tests pass (accounts,
  forex candles, crypto candles, tickers, specs).
- Execution drills are opt-in (`DERIV_EXECUTION_DRILLS=true`, demo only) and
  submit+cancel the minimum crypto multiplier stake then reconcile.

**Limitations:** Deriv trades options contracts, not spot lots; order volume is
the contract stake and price-based SL/TP is refused rather than silently
dropped. Cross-restart idempotency cannot be matched by a venue client id
(Deriv `buy` has none), so recovery is in-process only. Forex CALL/PUT trading
is unavailable outside venue hours; crypto MULTUP/MULTDOWN is available.

---

## Phase 9 — Market-context layer (branch `phase9/macro-context`)

### Economic calendar, explanations, heatmap and risk gate — DONE

- `context/calendar.py`: fetches Forex Factory via the faireconomy thisweek and
  nextweek JSON mirrors, parses `title`, `country`, `date`, `impact`,
  `forecast`, `previous`, normalizes every date to UTC and filters configurable
  currency codes. A failed source is recorded as a note and never blocks the
  working source.
- `context/explanations.py`: fixed curated glossary for NFP, FOMC, CPI, Core
  CPI, GDP, PCE, Core PCE, retail sales, unemployment and central-bank rate
  decisions. Every note includes the feed forecast and previous values when
  present. Non-curated titles get a neutral one-liner with no invented numbers.
- `context/heatmap.py`: CoinGecko top-N fetch, breadth math (percent up, median
  24h change, total market cap) and a plain English risk-on, risk-off or mixed
  read.
- `context/store.py`: SQLite `news_events`, `crypto_snapshots` and
  `crypto_coins` with idempotent upserts plus read-only dashboard helpers.
- `risk/news.py` and `risk/engine.py`: deterministic inclusive window test
  (default 30 minutes before and after) for High-impact events on either pair
  currency. The check is `NEWS_RISK` and is config-gated. A missing or empty
  calendar fails open and the check detail records that fact.
- Dashboard: major-event banner with live countdown, chronological calendar
  with impact badges, real forecast and previous values, curated explanations,
  major highlighting, and a top-25 crypto heatmap with breadth read. Mobile
  first CSS, hand written, no em or en dashes.
- `python -m aeigis.context collect` fetches and stores context and regenerates
  the dashboard. `aeigis-dashboard --fetch` is the alternative entry point.
- Env: `NEWS_FILTER_ENABLED`, `NEWS_WINDOW_MINUTES`, `NEWS_MIN_IMPACT`,
  `NEWS_CURRENCIES`, `HEATMAP_TOP_N`, `COINGECKO_VS`.

**Live collection (2026-12-11):** 74 USD/EUR/GBP/JPY events and 25 top coins.
The nextweek mirror returned HTTP 404 and a later thisweek retry returned HTTP
429; cached rows were kept and the failures were reported, not hidden.

**Test results:** full suite **641 passed, 2 skipped** (the two opt-in Deriv
tests). The live calendar integration test passed on the final run and skips on
any network error. New tests use saved Forex Factory and CoinGecko fixtures for
parsing, explanations, classifier, window math, breadth math, idempotent
storage, the risk gate and the rendered dashboard panels.

---

## Preset alignment — live alerts now use the measured config

### One preset name, one full config — DONE

- `BacktestConfig.for_preset(name)` is the single mapping from a preset name to
  the complete config (SMC gates, risk profile, execution rules). `PRESET_NAMES`
  lists every accepted name: `tcr`, `tcr_tuned`, `baseline`, `tradeable`,
  `tradeable_quality`, `legacy`. An unknown name raises instead of silently
  falling back.
- The evidence recorder, both CLIs and the live analyst call that one function,
  so the alert on the phone can no longer be produced by different stop, target
  or entry rules than the backtest that measured them.
- `AnalystMonitor` keeps the preset's SMC gates and execution rules (structure
  stop, breakeven at 1R, preset target) and only overrides what belongs to the
  analyst: risk percent, the news gate, slippage and sl buffer.
- Live preset default is now `tradeable`, the config measured over 180 days
  (307 trades, PF 1.006). `AEIGIS_SMC_PRESET` still overrides it.
- `AEIGIS_REWARD_MULTIPLE` is now optional. Unset means "use the preset target"
  (2R for tradeable); set it to force a different target, e.g. 3R.

**Test results:** full suite **784 passed, 9 skipped** (ccxt and network opt-ins).
New `tests/unit/test_preset_alignment.py` pins the preset mapping, the analyst's
use of it, the reward override and the recorder's acceptance of the new names.

---

## Entry guards: no dead-on-arrival stops, no stacked duplicates

### Found in the 30 day replay, then fixed — DONE

A 30 day replay of the `tradeable` preset (2026-11-13 to 2026-12-13, 61 trades,
win 21.3 percent, PF 0.69, net -832.93, max drawdown 17.7 percent, worst streak
14 losses) exposed two mechanical defects, not a strategy problem:

1. **Zero-distance stops, 12 of 61 trades (20 percent).** Structure stop landed at
   or inside the entry, so the trade opened already stopped (`entry == exit`,
   reason SL, R -0.00). Unexecutable plan, and it inflated the sample by a fifth.
2. **One idea stacked up to 3 times.** 17 clusters of same symbol, same direction,
   entries 20 to 60 minutes apart, because every M5 re-detection produced a new
   `setup_id` and `max_concurrent_positions=3` allowed it. One idea therefore
   carried about 3 percent risk instead of the 1 to 1.5 percent rule.

**Fixes:**
- `risk/engine.py`: new `stop_distance` check requiring at least `MIN_STOP_TICKS`
  (10) ticks between entry and stop. A degenerate structure stop is rejected
  instead of opened. Module constant, so `config_hash` and the golden fixtures
  keep their shape (the risk golden fixture was regenerated for the added check).
- `backtest/engine.py`: one position per symbol, enforced before a proposal is
  even evaluated. No second entry while a position on that symbol is open.
- `analyst/monitor.py`: `IDEA_COOLDOWN_SECONDS` (4 hours). After an alert is
  delivered for a symbol and direction, a re-detected setup on the same symbol
  and side is suppressed, so the phone cannot receive the same idea three times.

**Test results:** full suite **790 passed, 9 skipped**. New
`tests/unit/test_entry_guards.py` pins the stop distance rejection, the
one-position-per-symbol property across a winning and a losing run, and that no
opened trade carries a zero-distance stop.

### Replay after the entry guards (30 days)

Same window, same preset, `--step 2`, after the one-position-per-symbol rule:

| | before | after |
| --- | --- | --- |
| trades | 61 | 39 |
| win rate | 21.3% | 28.2% |
| profit factor | 0.69 | 1.41 |
| avg R | -0.127 | +0.169 |
| net | -832.93 (-8.3%) | +600.67 (+6.0%) |
| max drawdown | 17.7% | 4.8% |
| worst losing streak | 14 | 4 |
| overlapping positions | up to 3 stacked | 0 |

Correction to the earlier diagnosis: the "zero-distance stop" trades were NOT
degenerate entries. They are the intended breakeven stop (`breakeven_at_r=1.0`
moves the stop to the entry price, and that exit is labelled SL with R 0), so the
`stop_distance` guard rejected nothing in this run (`rejected=0`). The measured
improvement comes entirely from the one-position-per-symbol rule, which removed
the stacked copies of the same idea. Five same-direction clusters remain, but
they are sequential re-entries after the previous trade closed, not stacked risk.

One month is not evidence of an edge: the 180 day run was flat before these
fixes, so the 180 day confirmation is re-running at `--step 4` to see whether the
flattening holds over six months or was one lucky month.

### Gold removed from the traded set — DONE

`frxXAUUSD` is out of the default watchlist for the analyst, the evidence recorder
and the backtest runner (`TCR_SYMBOLS`). It is the only instrument that lost in
both independent 180 day windows: PF 0.59 (-1,559) before the entry guards and
0.70 (-724) after them. Every other instrument was positive in the later window.

Kept the New York session. Its PF is 0.64, but the user's own entry rule (1 to 3
PM WAT) maps to 12 to 14 UTC, which sits inside that bucket, so deleting the
session would delete hours he actually trades. A tighter session window is the
correct fix there and is a separate test.

Gold can still be tested explicitly with `--symbol frxXAUUSD`; it is excluded by
default, not removed from the code.

**Test results:** full suite **791 passed, 8 skipped**.

### Fail-open data fetch fixed — DONE

A 180 day no-Gold run produced a report with `frxGBPUSD` missing entirely
(0 trades) and every other symbol's trade count roughly halved. That cannot be
caused by removing Gold: `config_hash` was identical. Cause: `_fetch_history`
pages backwards and stops on the first empty page or `DataUnavailableError`, so
a venue hiccup returned a truncated series and the backtest quietly ran on
partial data with nothing in the report to say so.

- `forward/live.py`: new `_require_coverage` guard. `_fetch_history`,
  `fetch_symbol_data` and `fetch_dataset` accept `min_coverage`; above zero a
  short series raises `DataUnavailableError` naming the symbol, timeframe and
  counts.
- `backtest/tcr_runner.py`: research runs pass `min_coverage=0.6`. The first
  attempt used 0.9 and correctly aborted, but on a false positive: forex pairs
  only trade about 132 of 185 calendar days, so a healthy EURGBP H4 series is
  875 of 1230 bars (71 percent). A symbol that really dropped out lands near
  zero, so 0.6 catches the failure and allows market closures. Live loops keep
  the lenient default (a transient must not kill the recorder).
- Verified the data path is healthy for the symbol that vanished: a 60 day
  GBPUSD-only replay produced 14 trades (PF 0.72, -244.95), so that report was a
  data artifact, not a strategy result.

**Test results:** full suite **795 passed, 8 skipped** (new
`tests/unit/test_data_coverage.py`).

### Preset registry actually used by the backtest runner — DONE

`tradeable_tcr_hours` passed argparse and then died at run time with
"preset must be one of tcr, tcr_tuned, baseline, tradeable, tradeable_quality,
legacy". Cause: `backtest/tcr_runner.py` carried a SECOND hand-written
preset-to-config chain next to `BacktestConfig.for_preset`. Every other preset
was already delegated, so only the new name fell through.

- `tcr_runner.py`: all presets except `legacy` now go through
  `BacktestConfig.for_preset`. `legacy` keeps its explicit block because it uses
  a different risk profile and 2.5R target that predates the registry.
- `backtest/__main__.py`: `--preset` choices now come from `PRESET_NAMES`
  instead of a duplicated tuple.
- New `tradeable_tcr_hours` preset: same entries and exits as `tradeable` but the
  session filter restored to the playbook windows (08:00-10:00 and 13:00-15:00
  WAT). `tradeable` had widened them to 08:00-13:00 and 13:00-22:00 to
  manufacture sample size, and the extra hours are where every run bled.
- Guard added: a test walks every `PRESET_NAMES` entry through the CLI parser and
  through `for_preset`, so a name can no longer pass argparse and fail later.

**Test results:** full suite **797 passed, 8 skipped**.

### Dashboard chart symbols follow the traded watchlist — DONE

The chart selector was hardcoded to EUR/USD, BTC/USD and ETH/USD from the first
paper session, so the dashboard offered instruments the system no longer trades
and hid the four it does. `DEFAULT_CHART_SYMBOLS` is now derived from the analyst
watchlist through `from_deriv_symbol`, with the four traded pairs as a fallback.
Verified live: the payload lists EUR/GBP, GBP/USD, USD/CAD, BTC/USD and
`/api/candles` returns bars for all four (296, 296, 296, 500).

### Playbook-hours replay result, and live default switched — DONE

180 days, `tradeable_tcr_hours`, four instruments, guarded data (complete, all
four symbols traded):

| config | trades | win | PF | avg R | net | max DD | positive months |
| --- | --- | --- | --- | --- | --- | --- | --- |
| tradeable (08:00-13:00, 13:00-22:00 local) | 164 | 28.7% | 1.02 | +0.020 | +2.08% | 12.2% | 3/7 |
| tradeable_tcr_hours (08:00-10:00, 13:00-15:00 local) | 87 | 33.3% | 1.26 | +0.131 | +11.74% | 6.8% | 3/7 |

Every instrument positive under the playbook hours: BTC PF 1.24, EURGBP 1.52,
USDCAD 1.38, GBPUSD 1.03. Sessions all positive: ASIA +765, NEW_YORK +363,
LONDON +46. Frequency 3.4 trades per week.

Honest caveat: the six month total is one month. July is +1,007 of the +1,174;
without it the other six months are +167, which is flat. So this is the best
configuration measured so far and it matches the trader's own rules, but it is
not yet evidence of an edge.

Live default preset is now `tradeable_tcr_hours` for the analyst and the evidence
recorder (env `AEIGIS_SMC_PRESET` still overrides, `tradeable` restores the wide
window). Loops restarted on it.

**Test results:** full suite **796 passed, 9 skipped**.

### `aeigis explain`: why a setup was or was not taken — DONE

The trader reported setups he would have taken that produced no alert. Answering
that from memory is guesswork, so there is now a tool that replays the exact
production pipeline at one moment and prints every gate in order:

```
python -m aeigis.explain --symbol frxGBPUSD --at "2026-12-11 13:30"
```

- Times are playbook local time (WAT by default, `--offset-minutes` to change).
- Fetches H4/M15/M5 history ending at that moment, then runs `analyze` with the
  live preset, so nothing is approximated.
- Prints: entry window pass/fail with the reason, H4 bias and its notes, M15
  structure counts (BOS/CHoCH, last event), order blocks and open FVGs, the setup
  candidate with every documented gate, then the M5 confirmation flags, then one
  verdict line distinguishing four cases: outside the windows, no setup, setup
  rejected, or confirmed but blocked downstream (risk, news, market hours,
  delivery).
- First real run (GBP/USD, 2026-12-11 13:30 WAT): window PASS, H4 bias BEARISH
  with price in discount, M15 ranging, 61 BOS and 40 CHoCH events, 42 order
  blocks, no aligned setup built. That is the "no setup" verdict, and it is
  visible without guessing.

**Test results:** 5 new tests for time parsing and symbol handling.

### Repository layout: everything Aeigis lives inside AeigisTrade

Run logs, screenshots and local tool installs had drifted into the parent
`Test/` folder during debugging. They now live inside the repo and are ignored by
git:

- `logs/` — every run log (analyst, evidence, backtests, cloudflared, MT5)
- `screens/` — dashboard screenshots used for visual checks
- `tools/mt5/` — portable Wine, the MT5 prefix and the launcher (about 2.2 GB,
  never committed)

`.gitignore` gained `logs/`, `screens/`, `tools/`.

`AeigisDash` was not a separate application. `git worktree list` showed it as a
second checkout of THIS repository on the merged branch
`phase9/dashboard-redesign` (commit add9a32, already in main via 782e3db). Its
only unique file was `preview.html`, a rendered dashboard snapshot that can be
regenerated at any time. The worktree was removed and pruned; nothing tracked was
lost.

### Account-size awareness: `aeigis lots` — DONE

A demo account funded with 500 USD made the missing step obvious. Aeigis sizes in
its own volume units (Deriv contract units), which are NOT broker lots, so copying
its "size" into an Exness order would be wrong by orders of magnitude.

`python -m aeigis.lots --symbol GBP/USD --entry 1.30000 --sl 1.29800 --equity 500`
returns the lot size that risks exactly the configured percentage, rounded DOWN to
0.01, plus the actual risk in dollars. It handles quote-to-USD conversion (tries
`CAD/USD`, falls back to the inverse of `USD/CAD`) and refuses to size up: if the
broker minimum lot already risks more than the budget it prints the maximum stop
the account can carry instead.

Real numbers at 500 USD and 1.5 percent (7.50 USD per trade):
- GBP/USD, 20 pip stop: 0.03 lots, 6.00 USD risk
- USD/CAD, 25 pip stop: 0.04 lots, 6.94 USD risk
- EUR/GBP, 15 pip stop: 0.03 lots, 5.80 USD risk
- XAU/USD, 24.00 stop: NOT executable, 0.01 lots alone risks 24.00 USD
- BTC/USD, 1500.00 stop: NOT executable, 0.01 lots risks 15.00 USD

So at this account size gold and bitcoin are only tradeable with stops narrower
than 3.13 and 750.00 price units respectively.

`.env` now carries `AEIGIS_ACCOUNT_BALANCE=500` and `AEIGIS_RISK_PCT=1.5` so alerts
size for the demo account. Five new tests pin the sizing, the round-down rule and
the minimum-lot refusal.

### Paging retries on transient venue errors — DONE

The 500 USD 30 day replay aborted with
`cryBTCUSD M5: only 5590 of 10680 closed candles available`. A direct probe showed
paging itself is fine (page 2 walked back correctly with zero overlap), so the run
had lost pages to a transient venue error: `_fetch_history` used to `break` on the
first `DataUnavailableError`, which silently shortens the series.

- `forward/live.py`: a failed page is now retried up to 4 times in a row with a
  short backoff before giving up. A single hiccup no longer truncates the fetch,
  and a genuine failure still hits the coverage guard instead of producing a
  report on partial data.
- Combined with the earlier guard, the two failure modes are now separated:
  transient (retried, then fails loudly) and impossible (insufficient venue
  history, fails loudly with the counts).
