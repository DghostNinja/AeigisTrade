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
