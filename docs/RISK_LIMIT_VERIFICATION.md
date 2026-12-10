# RISK_LIMIT_VERIFICATION — Aeigis (Phase 8)

- **Review date:** 2026-12-10
- **Code under review:** commit `8234ede` (Phase 7) plus review tests
- **Authority model:** `aeigis.risk.engine.evaluate()` is a pure function of
  `RiskRequest` + `RiskConfig`; it imports no SMC, clock, network or AI code
  (`src/aeigis/risk/engine.py:1-6`; architecture guard
  `tests/unit/test_risk_architecture.py:22-38`).
- **Status legend:** **ENFORCED** = code rejects/blocks and a passing test exists;
  **PARTIAL** = mechanism exists but is inert/approximate/input-dependent;
  **UNENFORCED** = no code enforces the rule.

## 1. Matrix — `PROJECT_SPEC.md` §5 rules

| # | Spec §5 rule | Enforcing code (`file:line`) | Passing test (`file:line`) | Status |
|---|---|---|---|---|
| 1 | Risk per trade = 0.5% of equity (configurable) | `src/aeigis/risk/engine.py:267`, `:278-328`, `:365-375`; default `src/aeigis/risk/config.py:101` | `tests/unit/test_risk_sizing.py:10-55`, `:41-55`; `tests/unit/test_risk_engine.py:304-323` | **ENFORCED** |
| 2 | Maximum daily loss = 2% | `src/aeigis/risk/engine.py:558-571`; default `src/aeigis/risk/config.py:102` | `tests/unit/test_risk_engine.py:237-251` | **ENFORCED** |
| 3 | Weekly loss limit | `src/aeigis/risk/engine.py:573-585`; default `src/aeigis/risk/config.py:103` | `tests/unit/test_risk_engine.py:253-259` | **ENFORCED** |
| 4 | Maximum concurrent positions = 2 | `src/aeigis/risk/engine.py:431-439`; default `src/aeigis/risk/config.py:104` | `tests/unit/test_risk_engine.py:103-113` | **ENFORCED** |
| 5 | Minimum risk-to-reward = 1:2 (effective, after spread/slippage) | `src/aeigis/risk/engine.py:231-265`; default `src/aeigis/risk/config.py:105` | `tests/unit/test_risk_engine.py:97-101`; `tests/unit/test_risk_sizing.py:111-130` | **ENFORCED** |
| 6 | Mandatory stop loss | `src/aeigis/risk/engine.py:158-179`; default `src/aeigis/risk/config.py:106` | `tests/unit/test_risk_engine.py:72-83` | **ENFORCED** |
| 7 | No averaging down | `src/aeigis/risk/engine.py:470-500`; default `src/aeigis/risk/config.py:107` | `tests/unit/test_risk_engine.py:136-169` | **ENFORCED** |
| 8 | No uncontrolled martingale | `src/aeigis/risk/engine.py:535-556`; default `src/aeigis/risk/config.py:108` | `tests/unit/test_risk_engine.py:225-235` | **ENFORCED** |
| 9 | No automatic size increase after losses | `src/aeigis/risk/engine.py:512-533`; default `src/aeigis/risk/config.py:109` | `tests/unit/test_risk_engine.py:203-223` | **ENFORCED** |
| 10 | No trade on stale/incomplete market data | `src/aeigis/risk/engine.py:122-149`; default `src/aeigis/risk/config.py:111` | `tests/unit/test_risk_engine.py:31-49` | **ENFORCED (input-dependent — see R4)** |
| 11 | Position sizing from actual contract specs | `src/aeigis/risk/engine.py:99-120`, `:267-328` | `tests/unit/test_risk_sizing.py:10-109` | **ENFORCED** |
| 12 | Stop-loss and take-profit validation | `src/aeigis/risk/engine.py:154-205` | `tests/unit/test_risk_engine.py:72-95` | **ENFORCED** |
| 13 | Spread and commission calculations | `src/aeigis/risk/engine.py:207-218`, `:377-396` | `tests/unit/test_risk_sizing.py:111-130` | **ENFORCED (with R9 cost caveat)** |
| 14 | Slippage assumptions | `src/aeigis/risk/models.py:62`; `src/aeigis/risk/engine.py:212`, `:218`, `:380-382` | `tests/unit/test_risk_sizing.py:111-130` | **PARTIAL (caller-supplied value; default 0)** |
| 15 | Funding and swap costs where applicable | Spec fields exist: `src/aeigis/contracts/market.py:139-141`; **not read by the risk engine** | No test (no code) | **UNENFORCED** |
| 16 | Maximum total exposure | `src/aeigis/risk/engine.py:398-429`; default `src/aeigis/risk/config.py:112` | `tests/unit/test_risk_engine.py:116-122` | **ENFORCED (see R5, R8)** |
| 17 | Correlated-position exposure checks | `src/aeigis/risk/engine.py:441-468`; config `src/aeigis/risk/config.py:113-114` | `tests/unit/test_risk_engine.py:124-134` | **PARTIAL (R2: empty default)** |
| 18 | Daily and weekly loss limits | See rows 2–3 | See rows 2–3 | **ENFORCED** |
| 19 | Drawdown monitoring | `src/aeigis/risk/engine.py:587-604`; default `src/aeigis/risk/config.py:115` | `tests/unit/test_risk_engine.py:261-267` | **ENFORCED** |
| 20 | Consecutive-loss protection | `src/aeigis/risk/engine.py:32-38`, `:502-510`; default `src/aeigis/risk/config.py:110` | `tests/unit/test_risk_engine.py:182-201` | **ENFORCED** |
| 21 | Margin and liquidation-distance checks (leveraged) | `src/aeigis/risk/engine.py:606-665`; defaults `src/aeigis/risk/config.py:116-117` | `tests/unit/test_risk_engine.py:171-180`, `:269-302` | **PARTIAL (R7 heuristic)** |
| 22 | Trading-session filters | `src/aeigis/risk/engine.py:41-46`, `:151-152`; `SessionWindow` `src/aeigis/risk/config.py:36-95`; config `:118` | `tests/unit/test_risk_engine.py:51-70`; `tests/unit/test_risk_config.py:94-101` | **PARTIAL (R3: default 24/7)** |
| 23 | Emergency kill switch | `src/aeigis/risk/engine.py:88-97`; server-owned in MCP `src/aeigis/mcp/tools.py:275-280`, `:406-412` | `tests/unit/test_risk_engine.py:19-23`; `tests/unit/test_mcp_no_bypass.py:104-114` | **PARTIAL (R6: not persisted)** |
| 24 | Reject if any critical check fails | `src/aeigis/risk/engine.py:667-672`, `:694-717` | `tests/unit/test_risk_engine.py` (every rejection test); `tests/unit/test_risk_determinism.py:22-30` | **ENFORCED** |
| 25 | AI instruction cannot override risk restrictions | MCP forbidden keys `src/aeigis/mcp/tools.py:66-105`; narrow schema `src/aeigis/mcp/schemas.py:42-73`; result authority `src/aeigis/mcp/tools.py:281-285` | `tests/unit/test_mcp_no_bypass.py:82-114`; `tests/unit/test_security_review.py:91-114` | **ENFORCED in MCP; see R4 for input spoofing** |

## 2. Configuration defaults checked

Defaults are exactly the demo values required by the spec unless noted:

- 0.5% risk/trade, 2% daily, 2 concurrent, R:R ≥ 2, mandatory SL:
  `src/aeigis/risk/config.py:101-106`.
- No averaging down / martingale / post-loss size increase:
  `src/aeigis/risk/config.py:107-109`.
- Stale-data age 60s: `src/aeigis/risk/config.py:111`.
- Weekly default 5% (spec does not mandate a number), drawdown 20%, margin buffer
  20%, liquidation multiple 2×, max correlated positions 1, total exposure 1000%:
  `src/aeigis/risk/config.py:103`, `:112-117`.
- Config relationships (risk ≤ daily ≤ weekly, positive values) are validated:
  `src/aeigis/risk/config.py:150-172`; tests `tests/unit/test_risk_config.py:15-92`.

## 3. Flagged gaps (rules without full enforcement)

### R1 — Funding and swap costs: **UNENFORCED**
`SymbolSpec` carries `swap_long`, `swap_short`, `funding_interval_hours`
(`src/aeigis/contracts/market.py:139-141`), but no risk/backtest/paper code reads
them (grep for `swap|funding` in `risk/` and `backtest/` returns no use). The risk
engine's cost model only covers spread, slippage and commission
(`src/aeigis/risk/engine.py:207-218`, `:377-396`). This makes long-horizon and
leveraged results optimistic. `BACKTEST_NOTES.md` §2 already documents this.

### R2 — Correlated-position exposure: **PARTIAL / inert by default**
The check exists (`src/aeigis/risk/engine.py:441-468`) but the default
`correlation_groups` is empty (`src/aeigis/risk/config.py:114`), so the branch returns
`correlated_ok = True` for every symbol (`src/aeigis/risk/engine.py:446-448`). It is
only enforced when an operator supplies groups; the test supplies one explicitly
(`tests/unit/test_risk_engine.py:124-134`). Recommendation: ship a default
correlation map for the traded universe.

### R3 — Session filter: **PARTIAL / default 24/7**
The filter is correct when configured, but the default `trading_sessions=()` means
all times are allowed (`src/aeigis/risk/engine.py:42-43`;
`src/aeigis/risk/config.py:118`). This is a configuration gap, not a logic bug.
Overnight windows also apply the *moment's* weekday, so a Friday-night session that
crosses into Saturday is excluded unless Saturday is listed:
`src/aeigis/risk/config.py:87-95`.

### R4 — Risk state provenance: **HIGH — caller-supplied and not persisted**
Daily/weekly loss, consecutive-loss streak, peak equity, open positions, previous
volume, market-data time/completeness and the kill switch all come from the
`RiskRequest` (`src/aeigis/risk/models.py:41-66`). The engine trusts them. Through
MCP the schema lets a caller supply them (`src/aeigis/mcp/schemas.py:57-73`) and the
tool passes them straight through (`src/aeigis/mcp/tools.py:273-280`). There is no
`risk_state` table or server-side hydration. A caller/AI can therefore understate
losses/exposure or freshen data and pass checks. The engine is authoritative over
arithmetic, not over input truth. This is the highest-priority risk gap.

### R5 — Cross-symbol exposure underestimation when `existing_exposure` is omitted
`_estimate_existing_exposure()` uses `request.spec.contract_size` for the same
symbol but `1` for every other symbol (`src/aeigis/risk/engine.py:49-58`). A
caller that supplies `open_positions` but omits `existing_exposure` can therefore
understate exposure by orders of magnitude (e.g. a 100k-unit forex position becomes
`volume × price`). The backtester always supplies `existing_exposure`
(`src/aeigis/backtest/account.py:139-167`), but the MCP schema makes it optional
(`src/aeigis/mcp/schemas.py:67`). Recommendation: reject/flag missing
`existing_exposure` when open positions exist on other symbols, or require a spec
per position.

### R6 — Kill switch is not durable
The kill switch is a request boolean (`src/aeigis/risk/models.py:66`) or the
`AEIGIS_KILL_SWITCH` env read once at MCP construction
(`src/aeigis/mcp/tools.py:406-412`, `:448-463`). There is no persisted, auditable
kill-switch row. A restart with the env var removed re-arms trading. Recommendation:
persist a one-way kill switch in SQLite and require an explicit operator reset.

### R7 — Margin/liquidation check is a heuristic
`liquidation_distance = entry * equity / total_exposure` and a required multiple of
the stop distance (`src/aeigis/risk/engine.py:633-644`) are not the exchange's
maintenance-margin/liquidation formula. It is conservative-ish but not venue-accurate
for futures/funding accounts. Recommendation: use venue-provided maintenance margin
and max leverage.

### R8 — Total-exposure default is not conservative
`max_total_exposure_pct = 1000` (`src/aeigis/risk/config.py:112`) allows 10× equity
notional by default. It is enforced (`src/aeigis/risk/engine.py:398-429`) but the
default is not a capital-preservation setting. Recommendation: lower before LIVE.

### R9 — No explicit max-spread gate in the risk engine; cost-model caveat
Spread is priced into effective R:R/costs (`src/aeigis/risk/engine.py:207-218`,
`:377-396`) but the risk engine has no `max_spread` rejection. The backtester/forward
only pass a `spread_ok` flag to SMC when configured
(`src/aeigis/backtest/engine.py:120-133`, `src/aeigis/forward/engine.py:351-364`). Also, the
CCXT adapter stores the taker **rate** in `commission_per_lot`
(`src/aeigis/adapters/ccxt/adapter.py:279`), while execution multiplies it directly by
volume (`src/aeigis/backtest/execution.py:130`), understating crypto commission by the
price factor. Our real-data run therefore supplied a manual `price × 0.1%` override
(see `EVIDENCE_REVIEW.md`).

### R10 — Broker minimum-stop-distance, and spec freshness, are not checked
The engine validates SL side and distance for sizing (`src/aeigis/risk/engine.py:158-179`)
but never validates a broker minimum stop distance (no field in `SymbolSpec`) or the
freshness of `specs_verified_at` (`src/aeigis/contracts/market.py:143`). The
architecture lists the min-stop check (`ARCHITECTURE.md:311`) but code does not
implement it. Recommendation: add `min_stop_distance` to `SymbolSpec` and reject
stale specs.

### R11 — No live execution gate exists to consume the verdict
Within the backtester and paper engine, fills occur only for an approved
`RiskDecision` (`src/aeigis/backtest/account.py:150-175`;
`src/aeigis/forward/engine.py:431-505`), and the forward package has no order path
(`tests/unit/test_forward_engine.py:447-465`). But there is no live order submitter to
enforce “single-use verdict, input-hash re-check” at submit time
(`ARCHITECTURE.md:320`). That gate is **UNBUILT**.

## 4. Test evidence

- Risk suite (engine, sizing, determinism, config, architecture): all green before
  and after this review.
- Full suite after adding review tests: **443 passed, 5 skipped** (OANDA live tests
  skip without credentials).
- Every rule in rows 1–14, 16, 18–20, 24–25 has a dedicated pass/fail test as cited.
  Rows 15, 17, 21–23 are flagged above.

## 5. Required risk work before GO

1. Persist and server-hydrate all risk state; make the kill switch durable (R4, R6).
2. Reject missing cross-symbol exposure or require per-position specs (R5).
3. Add funding/swap to the cost model (R1).
4. Ship a default correlation map and session policy (R2, R3).
5. Add broker min-stop-distance and spec-freshness checks (R10).
6. Add an explicit max-spread gate and fix crypto commission units (R9).
7. Replace the liquidation heuristic with venue maintenance-margin data (R7).
8. Build the execution submit gate that re-validates the verdict hash (R11).
