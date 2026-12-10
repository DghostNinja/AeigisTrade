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
