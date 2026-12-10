# EVIDENCE_REVIEW — Aeigis (Phase 8)

- **Review date:** 2026-12-10
- **Code under review:** commit `8234ede` (Phase 7) plus review tests
- **Purpose:** state exactly what historical/forward evidence the system can and
  cannot produce, and report one real free-data run clearly labelled as a
  **limited-sample smoke test — not proof of profitability**.

> **Headline:** the system can produce deterministic historical backtests, paper
> forward replays, metrics, breakdowns, reproducible reports, forward-vs-backtest
> comparisons and behaviour-drift reports. It **cannot** produce live execution
> evidence, broker fills/reconciliation, multi-week forward evidence, funding/swap
> P&L, journal/Notion records, or alerts. The real-data smoke below produced **one
> trade**, which is statistically meaningless.

---

## 1. What evidence the system can produce

### 1.1 Historical backtesting (Phase 5)

- Deterministic chronological M5-close loop reusing the production SMC coordinator
  and risk engine (no forked strategy logic):
  `src/aeigis/backtest/engine.py:1-25`, `:50-120`;
  architecture guard `tests/unit/test_backtest_architecture.py`.
- Realistic fill model: half-spread + slippage, per-side commission, SL/TP from
  high/low, gap handling, `SL_FIRST` default tie-break, optional partial fills:
  `src/aeigis/backtest/execution.py:1-17`, `:116-236`.
- Multi-symbol account/equity and concurrency/exposure checks fed to the risk
  engine: `src/aeigis/backtest/account.py:92-175`.
- Required metrics: total trades, win rate, profit factor, net P&L, max drawdown,
  avg R, expectancy, avg win/loss, consecutive wins/losses, recovery factor,
  Sharpe/Sortino (per-trade, not annualised), costs, and breakdowns by
  symbol/timeframe/session/regime/side: `src/aeigis/backtest/metrics.py:1-280`.
- Chronological train/validation/test splits, rolling walk-forward windows and a
  deterministic parameter-sensitivity runner (selection on train/validation only):
  `src/aeigis/backtest/splits.py:1-289`.
- Deterministic JSON + Markdown reports with engine/code/git version, config/SMC/
  risk hashes, dataset reference and data period:
  `src/aeigis/backtest/report.py:110-180`;
  tests `tests/unit/test_backtest_report.py:22-41`, `:72-84`, `:112-119`.

### 1.2 Forward / paper testing (Phase 7)

- `PaperEngine` consumes closed candles and runs the same
  `smc.mtf.analyze → proposal → risk.evaluate` pipeline with the same execution
  helpers as the backtester: `src/aeigis/forward/engine.py:1-14`, `:328-512`.
- Records every evaluation, confirmed signal, risk decision, paper entry/exit,
  missed opportunity and equity point in SQLite:
  `src/aeigis/forward/engine.py:371-512`, `:514-587`;
  schema `src/aeigis/forward/store.py:26-185`.
- Live polling wrapper fetches recent closed candles and feeds the deterministic
  engine; PAPER only, no order path: `src/aeigis/forward/live.py:126-242`;
  guard test `tests/unit/test_forward_engine.py:447-465`.
- Forward-vs-backtest comparison (trade count, win rate, avg R, net P&L, config and
  data-period match): `src/aeigis/forward/comparison.py:69-129`.
- Behaviour-drift / regime-shift report: `src/aeigis/forward/behavior.py:85-172`.

### 1.3 Reproducibility

- Frozen, SHA-256-hashed SMC/risk/backtest configs:
  `src/aeigis/smc/config.py:39-53`, `src/aeigis/risk/config.py:174-176`,
  `src/aeigis/backtest/config.py:102-112`.
- Deterministic output tests: risk `tests/unit/test_risk_determinism.py:22-66`;
  backtest `tests/unit/test_backtest_report.py:72-84`; paper
  `tests/unit/test_forward_engine.py:295-331`.
- Fresh-run reproducibility test added by this review:
  `tests/unit/test_recovery_review.py:66-84`.

---

## 2. What evidence the system **cannot** produce

| Missing evidence | Why / evidence |
|---|---|
| Live order fills and broker confirmations | No execution package or order method exists; PAPER-only (`PROGRESS.md:212`, `DECISIONS.md:77`; `tests/unit/test_forward_engine.py:447-465`). |
| Local-vs-broker reconciliation, rejected/delayed/partial fills | No orders/fills/reconciliations tables or code (`src/aeigis/forward/store.py:26-185` contains none). |
| Multi-week continuous forward evidence | No scheduler/daemon/checkpoint; `LivePaperRunner` is an in-process polling loop (`src/aeigis/forward/live.py:167-242`). No session has been run continuously. |
| Requirement-level forward statistics (trade count, duration, coverage, confidence) | Spec §7 thresholds were never defined or met; `DECISIONS.md` does not record them. |
| Funding/swap and exchange maintenance-margin P&L | Costs omit funding/swap (`BACKTEST_NOTES.md` §2; `src/aeigis/risk/engine.py:207-218`); margin check is a heuristic (`src/aeigis/risk/engine.py:633-644`). |
| Latency, order-book depth, queue position, requotes | Fill model assumes mid candles + constant spread/slippage (`src/aeigis/backtest/execution.py:1-17`; `BACKTEST_NOTES.md` §2). |
| Real slippage distribution | Slippage is a caller-supplied constant (`src/aeigis/risk/models.py:62`). |
| Journal/Notion evidence | No `journal/` or Notion code; marked TODO (`DECISIONS.md:77`, `INTEGRATION.md:161-166`). |
| Monitoring/alerts evidence | No `notify/` package; none of spec §11 is implemented. |
| Human approval/authorization evidence | No approval workflow or LIVE mode (`PROGRESS.md:212`, `DECISIONS.md:66`). |
| Survivorship/listing-change handled data | Caller responsibility; documented in `BACKTEST_NOTES.md` §4. |

---

## 3. Real free-data run — LIMITED-SAMPLE SMOKE (not proof)

### 3.1 Method

- Source: **Binance public OHLCV via CCXT** (no API keys), fetched 2026-12-10.
- Symbol: **SOL/USDT** (also attempted BTC/USDT and ETH/USDT).
- Engine: production defaults (SMC H4 bias / M15 setup / M5 confirmation;
  risk 0.5%/trade, 2% daily, 2 concurrent, R:R ≥ 2; reward multiple 2.5,
  `SL_FIRST`).
- Dataset: H4 400 bars, M15 2400 bars, M5 6000 bars. M5 window
  **2026-11-19T17:30Z → 2026-12-10T20:00Z**; H4 context starts 2026-09-22.
- Cost assumptions:
  - Spread = observed ticker ask−bid at fetch = **0.01 USD** (unrealistically
    constant/tight over 3 weeks).
  - Commission = **last close at fetch (60.24) × 0.1% = 0.06024 per unit per
    side** (manual override; approximate because the trade filled at 68.255,
    so this slightly understates commission — see §5 cost caveat).
  - Slippage = **0**.
  - Funding/swap = **not modelled**.
- Initial balance: 10,000 USD. No parameter search, no warm-up, no walk-forward run.
- Report saved outside the repo at `/tmp/aeigis_sol_report.json`; not committed.

### 3.2 Result (genuine output, 1 trade)

| Metric | Value |
|---|---|
| Total trades | **1** |
| Wins / losses / breakeven | 1 / 0 / 0 |
| Win rate | 1.0 (1/1 — meaningless) |
| Profit factor | n/a (no losing trades) |
| Net P&L | **+86.33 USD** |
| Net return | **+0.8633%** |
| Total costs | 11.05 USD (commission 10.20, spread 0.85) |
| Average R | **1.727** |
| Expectancy / trade | +86.33 USD |
| Max drawdown | 22.02 USD (**0.2195%** of 10k) |
| Recovery factor | 3.921 |
| Sharpe / Sortino | n/a (single trade) |
| Max consecutive losses | 0 |

Trade ledger:

- SHORT **SOL/USDT**, entry **68.255** (raw 68.26) at 2026-11-21T07:00Z,
  stop **68.720**, target **67.110**, volume **84.676**.
- Exit **67.115** via **TP** at 2026-11-21T08:05Z; gross 96.53, net 86.33,
  R = 1.727, commission 5.10 + 5.10, spread/slippage cost 0.85.
- Regime tag: `TREND_DOWN`; session tag: `ASIA`.
- Baseline (SOL buy-and-hold over the same M5 window): **−18.52%**
  (start close 73.93 → end close 60.24). Strategy excess = +19.38 percentage
  points.
- Risk rejections recorded: **0** (only one proposal was generated; the SMC
  pipeline is sparse on this sample).

Reproducibility metadata from the run:

- engine `aeigis-backtest-1.0`, SMC `aeigis-smc-1.0`
- `config_hash` `135066de49512854e19d53636f83913918d5582c30c79a1031a04d09c6a1271e`
- `smc_config_hash` `084516cec1ef588b2e653195b10ab94c6103551d39670fa5957a89e4568a6afb`
- `risk_config_hash` `db7c6716c0331d2bf917e461c68d39031ab74e6ef864674c64568ae235f4ac7c`
- dataset ref `ccxt:binance:SOL/USDT:H4/M15/M5:2026-12-smoke-limited`

### 3.3 Zero-trade smoke runs

Using the same defaults on shorter windows produced **0 trades**:

| Symbol | M5 bars | Approx. M5 window | Trades |
|---|---|---|---|
| BTC/USDT | 1,500 | ~5 days | 0 |
| BTC/USDT | 3,000 | ~10 days | 0 |
| ETH/USDT | 3,000 | ~10 days | 0 |
| SOL/USDT | 3,000 | ~10 days | 0 |
| SOL/USDT | 6,000 | ~21 days | 1 |

A zero-trade report is a valid outcome and consistent with the strategy being
selective (see `BACKTEST_NOTES.md` §8). It is **not** evidence of skill.

### 3.4 Why this is not proof of profitability

1. **Sample size:** one trade, one symbol, ~3 weeks. Win rate, profit factor and
   Sharpe/Sortino are undefined at this sample size.
2. **No walk-forward/OOS on real data:** the library supports splits/walk-forward
   (`src/aeigis/backtest/splits.py`), but this run used one fixed config over one
   window. No parameter selection, no out-of-sample confirmation.
3. **Optimistic costs:** constant 0.01 spread, zero slippage, no funding/swap, and
   commission that may still be understated (§5).
4. **No execution realism:** no latency, order-book depth, requotes or partial
   re-fills.
5. **Data provenance:** public exchange candles, not the broker/exchange account
   that would actually trade; survivorship/listing changes are not handled.
6. **Single regime:** the window is a downtrend; a short won. No regime coverage.

### 3.5 Anti-lookahead / walk-forward caveats

- Datasets reject forming candles, duplicates and misordered series:
  `src/aeigis/backtest/market.py:14-48`.
- The SMC `closed_candles()` gate is the lookahead boundary; tests truncate future
  candles and inject extreme future prices without changing past decisions:
  `tests/unit/test_backtest_engine.py:141-186`.
- Splits are chronological and non-overlapping, but self-contained: no warm-up
  history is prepended, which understates signals at slice starts
  (`BACKTEST_NOTES.md` §6).
- Walk-forward design allows selection on train/validation only, but there is no
  multiple-testing correction or stability check. A high in-sample score is not an
  edge (`BACKTEST_NOTES.md` §6).
- This review did **not** run a real-data walk-forward; doing so is required before
  evidence can inform a GO.

---

## 4. Minimum evidence package required before GO

1. Multi-week to multi-month **PAPER** run on persistent storage, across at least
   one trending and one ranging regime, with restart mid-session.
2. Real-data walk-forward/OOS report with parameter selection confined to
   train/validation and a documented stability check.
3. Forward-vs-backtest divergence report (`compare_forward_to_backtest`) with no
   unresolved material divergence.
4. Costs that include realistic spread distribution, slippage, commission and
   funding/swap.
5. Broker-specific contract specs, min-stop distances and margin rules.
6. Execution evidence from a broker **paper/demo** account (still no live capital),
   including rejected/partial/delayed orders and reconciliation.
7. Journal/audit trail sufficient to trace every trade to data + strategy version +
   decision (`PROJECT_SPEC.md` §14.10).

Until then, no metric produced here should be presented as expected live
performance.

---

## 5. Cost-model caveat found during this review

The CCXT adapter stores the exchange **taker fee rate** (e.g. `0.001`) in
`SymbolSpec.commission_per_lot` (`src/aeigis/adapters/ccxt/adapter.py:279`), while
the execution model multiplies `commission_per_lot × volume` directly
(`src/aeigis/backtest/execution.py:130`, `src/aeigis/backtest/account.py:189`).
For crypto, a per-unit monetary commission is `price × rate`, so the adapter's value
understates commission by roughly the price factor. The real-data run above used a
manual `last_close × 0.1%` override to avoid this. This is a **cost-realism bug to
fix before trusting crypto P&L**; it does not affect risk-rule blocking.
