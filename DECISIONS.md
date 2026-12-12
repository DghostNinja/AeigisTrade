# DECISIONS LOG

Source of truth for requirements: `PROJECT_SPEC.md`. Architecture: `ARCHITECTURE.md`.

---

## D1 — 2026-12-10 — Forex/market data source for Phase 2: OANDA + CCXT (MT5 deferred)

**Decision:** Use **OANDA v20 REST API** (free practice account) for forex/metals/CFD, and **CCXT** for crypto. **Do not** implement MT5 in Phase 2.

**Why:**
- MT5 terminal + `MetaTrader5` Python package are **Windows-only** (verified: all wheels `win_amd64`; `pip install` fails on Linux).
- Wine path works but is fragile for real capital (bot must run in Windows-Python-in-Wine; upstream updates break it; no official support).
- Cost constraint: no paid services (MetaApi rejected). OANDA practice + CCXT are **free** and **Linux-native**.
- OANDA v20 covers forex/metals/CFDs over clean REST; CCXT covers crypto directly to exchanges (public OHLCV needs no keys).

**Constraint kept:** all market adapters sit behind a common `MarketDataAdapter` interface, so a future **MT5/Wine** or **MetaApi** backend can be added without touching the deterministic engines.

**Security:** credentials only via environment / `.env` (gitignored). Never hardcode, log, or commit secrets. Minimum API scopes; no withdrawal permissions.

**Phase gate:** Phase 2 is data infrastructure only. No SMC engine, risk engine, execution, backtesting, or UI until later phases.

---

## D2 — 2026-12-10 — Phase 5 backtest semantics

**Decisions / ambiguities resolved:**
- **Reuse, do not fork:** the backtester calls `aeigis.smc.mtf.analyze` and
  `aeigis.risk.engine.evaluate` directly; an architecture test asserts identity
  and that no SMC/risk logic is redefined.
- **Fill model:** candles are mid prices. Long entries pay `spread/2 + slippage`,
  exits receive `spread/2 + slippage` (mirrored for shorts), so round-trip cost
  equals the risk engine's `spread + 2*slippage` model. Commission is charged
  per lot on entry and exit.
- **SL/TP resolution:** triggered by raw M5 high/low. If both are hit in one
  bar, default tie-break is `SL_FIRST` (worst case). A gap through SL fills at
  the worse open; a favorable gap through TP gets no gap credit (fills at TP).
- **Proposal policy:** entry at the close of the first M5 bar where the SMC
  confirmation is true; one evaluation per setup (rejected setups are not
  retried); no pyramiding/averaging/trailing.
- **Sizing/risk:** the risk engine is authoritative for volume, R:R, exposure,
  concurrency, daily/weekly loss, drawdown, correlation and session checks.
- **End of data:** open trades are force-liquidated with costs at the last known
  close so every trade has an outcome (`END_OF_DATA` reason). This is a
  reporting artifact documented in `BACKTEST_NOTES.md`.
- **Splits:** chronological, non-overlapping, self-contained (no warm-up
  history prepended); parameter selection may use train or validation only,
  never the test slice.
- **Risk-adjusted metrics:** Sharpe/Sortino use per-trade returns and are not
  annualised (documented in the report and notes).
- **Reports:** deterministic JSON + Markdown, no matplotlib/images and no
  hypothesis. Golden tests are plain pytest.

---

## D3 — 2026-12-10 — Phase 6 MCP tool and security contract

**Decisions / ambiguities resolved:**
- **SDK:** use the official Python MCP SDK, pinned to `mcp==2.3.0` /
  `mcp-types==2.3.0`; verified import on CPython 3.14.11. A stdlib JSON-RPC
  fallback was not needed.
- **Thin layer:** MCP tools call `smc.mtf.analyze`, `risk.engine.evaluate`,
  `backtest.run_backtest` and the existing adapters directly; they add no SMC,
  risk or backtest logic. The same callable class backs the server and tests.
- **Tool set:** only `market_data_get`, `smc_analyze`, `risk_evaluate`,
  `backtest_run`. No approve/execute/journal/forward-test/live tools.
- **Risk ownership:** `risk_evaluate` uses a server-owned `RiskConfig` and
  kill switch. Its input schema omits `kill_switch`, approval flags, override
  flags and every risk-limit field; unknown fields are rejected. A REJECTED
  verdict is terminal for that call and cannot be turned into approval.
- **Strategy/risk pinning:** `smc_analyze` accepts no config. `backtest_run`
  accepts only `initial_balance` and execution-realism settings; `risk`, `smc`,
  `kill_switch`, `reward_multiple` and `sl_buffer` are rejected.
- **Market data:** `market_data_get` calls the existing OANDA/CCXT adapters with
  `include_forming=False`, filters through `closed_only`, and returns a
  freshness report. It never fabricates missing candles.
- **Unbuilt capabilities:** journal, forward testing and live execution are
  marked TODO in the skills and INTEGRATION.md; no results are fabricated.

---

## D4 — 2026-12-10 — Deriv new API supersedes OANDA for the first real adapter

**Decision:** Implement the first real broker adapter against the **new Deriv
API** (`https://api.derivws.com`) and mark the OANDA v20 adapter as
**superseded for new work** (kept for legacy reads/tests). The old classic
WebSocket endpoint `wss://ws.derivws.com/websockets/v3` is **down** (HTTP 520
for every app id) and must not be used.

**Verified discovery (live, demo):**
- REST is used for account setup and auth: `GET /trading/v1/options/accounts`
  and `POST /trading/v1/options/accounts/{accountId}/otp`. Auth headers are
  `Authorization: Bearer <DERIV_API_TOKEN>` and `Deriv-App-ID:
  <DERIV_APP_ID>`.
- Market data is **WebSocket-only**: `ticks_history` with `style=candles` +
  `granularity` gives OHLC for forex (`frxEURUSD`) and crypto (`cryBTCUSD`);
  `ticks` gives bid/ask/quote. Candles carry no volume, so `volume=0.0`.
- Trading is **WebSocket-only** on the OTP-authenticated demo/real socket:
  `proposal` -> `buy` (contract id) -> `portfolio` / `proposal_open_contract`
  -> `cancel` or `sell`. Proposal ids are session-scoped, so proposal+buy run
  on one socket. Deriv trades options contracts (CALL/PUT for forex;
  MULTUP/MULTDOWN for crypto), not spot lots.
- Public market data needs no auth and requires no OTP.

**Mapping:** LONG/SHORT -> CALL/PUT (forex) or MULTUP/MULTDOWN (crypto);
order `volume` is the contract **stake** in account currency. A contract that
opens is `SUBMITTED` (not terminal) so it can be closed; `cancel` tries the
native cancel and falls back to a market `sell` for non-cancellable contracts.

**Safety:** `DERIV_DEMO=true` by default. Demo mode resolves only
`account_type == "demo"` accounts. Execution on a real account requires both
`demo=False` and `allow_live=True`; drill tests additionally require
`DERIV_EXECUTION_DRILLS=true` and never run by default. Tokens and OTP URLs
are never logged or included in exceptions/`repr`.

**Known limits:** Deriv `buy` has no client-order-id field, so idempotency is
guaranteed in-process (and by the local order store) but cannot be recovered by
the venue after a process restart. Price-based SL/TP is not mapped by options
contracts, so `DerivBroker.submit` refuses such requests rather than dropping
them silently.

**Closed-candle discipline:** Deriv does not flag the forming candle, so the
adapter computes `is_closed = open_time + timeframe <= now`; `include_forming`
filters the live bar and downstream engines still receive closed candles only.

---

## D5 — 2026-12-10 — Read-only Deriv paper session over the production pipeline

**Decision:** Run PAPER mode directly against Deriv's public market data with
the existing deterministic pipeline (`smc.mtf.analyze` -> risk engine ->
forward simulated fills). The live wrapper is the only I/O layer; it fetches
closed candles, never constructs an execution broker, and never calls an order
method. The deterministic core and Phase 5/7 planning semantics are unchanged.

**Implementation choices:**
- **Deep history:** `forward.live` pages backwards with `end` because Deriv caps
  a single response at roughly 2,000 points. Pages are de-duplicated and the
  partial first bar at a page boundary is dropped when it is not aligned to the
  timeframe. No bar is shifted, interpolated or fabricated.
- **Common window:** multi-symbol sessions are trimmed to the intersection of
  the fetched M5 windows. H4/M15 bars before that window are retained only as
  warm-up; bars closing after the end are discarded (no future data).
- **Costs:** the live bid/ask spread is sampled once per symbol at fetch time;
  slippage is a small fixed per-side assumption; explicit commission is zero
  because Deriv options embed cost in the quoted spread. This is a bounded
  approximation, not a historical spread model.
- **Paper volume normalization:** Deriv reports a minimum *stake* of one
  account-currency unit, but simulated fills are price-unit based
  (`tick_value / tick_size == 1`). The paper session sets the simulated minimum
  volume to the venue volume step (0.01) so sized fills are executable. This
  override is simulation-only and never changes the real adapter constraints.
- **Volume:** Deriv candles carry `volume=0`. The SMC, risk and validation paths
  never read volume; per-candle validation treats zero volume as non-negative.
  Expected FX weekend/closure gaps are reported, not filled.
- **Comparison:** the same dataset/config is replayed by the production
  backtester. An exact match is a **path-consistency check**, not independent
  out-of-sample evidence and not proof of profitability.
- **Guard:** tests assert the live paper runner touches only
  `get_symbol_spec` / `get_candles` / `get_ticker` and that offline adapters with
  execution traps are never called.

**Observed limitation:** the production `size_increase_after_losses` guard
compares raw volumes across different symbols. In a multi-symbol session this
can reject a valid setup on another instrument. It is recorded as a missed
opportunity and reported rather than hidden.

---

## D6 — 2026-12-11 — Market-context layer and the news risk gate

**Decision:** add a read-only market-context layer under `aeigis.context` and a
deterministic `NEWS_RISK` check inside the existing risk engine.

**Why:**
- The calendar and crypto breadth are context, not strategy. They are fetched
  into SQLite and rendered by the dashboard; they do not size trades or change
  SMC output.
- The risk engine must stay pure and deterministic. The caller passes
  `NewsEvent` rows in `RiskRequest`; `risk.news.news_risk` performs only an
  inclusive time-window test. The engine reads no clock, database or network.
- The filter is optional and off by default (`news_filter_enabled=False`).
  `risk_config_from_settings` bridges the `NEWS_*` environment values into a
  frozen `RiskConfig` at the application edge.
- An empty or missing calendar fails open with an explicit check detail. A
  reachable feed with no matching event also passes. This avoids turning a
  data outage into a blanket trading halt while keeping the condition visible.

**Data sources:** Forex Factory via the faireconomy JSON mirror for the
thisweek and nextweek feeds, and CoinGecko markets for the top-N heatmap. A
failed source is recorded as a note; the collector does not fabricate rows.

**Explanation rule:** curated notes are fixed text. Only feed-supplied forecast
and previous values are shown. A title outside the curated list gets a neutral
one-liner rather than a guessed reaction.

---

## D7 — 2026-12-12 — Analyst Telegram delivery layer (research/paper only)

**Decision:** add an `aeigis.analyst` delivery layer that monitors a Deriv
watchlist, runs the existing deterministic SMC and risk engines on live closed
candles and sends a formatted Telegram plan. It is a notification surface, not
an execution path.

**Implementation choices:**
- **Reuse, do not fork:** `monitor.py` calls `smc.mtf.analyze` and `plan.py`
  calls the production `backtest.proposals.build_proposal` plus
  `risk.engine.evaluate`. No SMC, sizing, SL/TP or risk rule is redefined.
- **Closed candles only:** H4/M15/M5 bars are fetched with
  `include_forming=False`, future-closing bars are dropped defensively, and the
  existing `data.freshness.check_freshness` gate rejects stale series per
  timeframe. A bad symbol is logged and skipped; the loop never crashes.
- **Plan contents:** entry at the last closed M5 close, stop at the originating
  order block with the configured buffer, target from the configured reward
  multiple, and the risk engine's authoritative final volume, monetary risk
  and effective R:R. Risk percentage and paper balance come from
  `AEIGIS_RISK_PCT` and `AEIGIS_ACCOUNT_BALANCE`.
- **News context:** cached calendar rows are read from SQLite. The plan always
  carries a deterministic note and an NFP/CPI/FOMC window warning. The risk
  engine's news gate is optional and uses the existing `NewsEvent` input.
- **Delivery:** `notify.py` posts `sendMessage` through `httpx` only, with a
  timeout, HTML parse mode, previews disabled, and token-free logging.
  `--dry-run` prints the exact message and performs no network call.
- **De-duplication:** keys are `symbol|timeframe|setup_id` and persist in
  `data/analyst_state/dedupe.json`. A key is suppressed while its setup is
  valid; after expiry it may re-alert only after the configured cooldown.
- **Journal:** every delivered plan is appended to the forward SQLite store as
  a confirmed `SignalRecord` under an `analyst-paper:<symbol>` session. No
  entry, exit, order or fill is written, so a plan can never look executed.
- **Scope:** no order-submission code exists in the package, and a live
  Telegram message is never sent by the test suite.
