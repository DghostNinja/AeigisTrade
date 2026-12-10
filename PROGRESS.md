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

## Phase 3 — Deterministic SMC engine: NOT STARTED
