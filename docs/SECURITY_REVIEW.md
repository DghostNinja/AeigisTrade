# SECURITY_REVIEW — Aeigis (Phase 8)

- **Review date:** 2026-12-10
- **Code under review:** commit `8234ede` (Phase 7), before this review commit
- **Scope:** credential handling, withdrawal capability, MCP no-bypass, authorization
  boundaries, input validation, SQL parameterization, dependency/secret scan.
- **Method:** direct source inspection, repository/secret grep, `git ls-files`,
  `uv pip check`, and the existing + newly added test suite. Claims below cite
  `file:line`. Anything that could not be verified is marked **UNVERIFIED** or
  **GAP** rather than assumed.

## 1. Verdict

| Area | Result |
|---|---|
| Secrets sourced only from env / `.env` | **PASS** (code path) |
| Secrets redacted in repr/errors/logging views | **PASS** for configured views; **GAP** for `.env` file permissions / process env |
| Secrets committed to git | **PASS** (no `.env`; only `.env.example` tracked; no secret patterns found) |
| Withdrawal capability in code | **PASS** (no withdrawal/transfer/order-submit code exists) |
| Actual broker key scopes | **UNVERIFIED** (no credentials; must be checked at the broker) |
| MCP no-bypass (`risk.engine` sole authority, REJECTED immutable) | **PASS** for computation/approval; **GAP** for provenance of risk inputs |
| Authorization boundaries for live approval | **UNBUILT** (no live execution/approval workflow exists) |
| Input validation | **PASS** for implemented tools; documented trust boundaries below |
| SQL parameterization | **PASS** for all values; latent dynamic-identifier risk noted |
| Dependency/CVE scan | **PARTIAL** (pins + `uv pip check` only; no CVE scanner available) |

**Security conclusion: not a live-ready security sign-off.** No credential leak or
withdrawal path was found in the implemented code, but the system has no live
execution/approval path to authorize, no persisted risk state, and the MCP risk
tool trusts caller-supplied account/market state. Those are blocking gaps for LIVE.

---

## 2. Credential handling

### 2.1 Secrets come only from the environment / `.env`

- `Settings` is the only credential loader and reads `OANDA_API_TOKEN`,
  `OANDA_ACCOUNT_ID`, `CCXT_API_KEY`, `CCXT_API_SECRET` from env:
  `src/aeigis/config/settings.py:59-81`.
- Secret fields are declared `repr=False`:
  `src/aeigis/config/settings.py:28`, `:32-33`.
- `Settings.redacted()` masks all secret fields with `***`:
  `src/aeigis/config/settings.py:43-56`.
- `.env.example` contains empty secret placeholders and says never to commit real
  credentials: `.env.example:1-3`, `:6-8`, `:11-13`.
- `.env`, `.env.*`, databases and coverage artifacts are gitignored:
  `.gitignore:2-4`, `:10-16`, `:26-31` (example is explicitly re-included at
  `.gitignore:4`).

### 2.2 Secrets are not logged or leaked by errors

- No `print()`, `logging`, or `logger` call exists anywhere in `src/aeigis`
  (verified by grep); adapters therefore do not log payloads or headers.
- OANDA stores the token only in the session auth header and never in `repr`/
  exception text; auth failures return a message without the token:
  `src/aeigis/adapters/oanda/adapter.py:76-93`, `:103-117`.
- CCXT wraps authentication failures with a generic message and never includes
  the key/secret: `src/aeigis/adapters/ccxt/adapter.py:89-121`.
- Tests assert this behaviour: `tests/unit/test_oanda_adapter.py:356-366`
  (token/Bearer absent from the exception), `:432-438` (settings repr/redacted),
  `tests/unit/test_settings.py:61-76` (redaction + repr),
  `tests/unit/test_ccxt_adapter.py:353-357` (credentials absent from adapter repr).
- New review test: `tests/unit/test_security_review.py:60-62` asserts OANDA
  adapter `repr` does not leak the token.

### 2.3 Secrets in git / repository

- `git ls-files` shows only `.env.example`; no `.env`, database, key or PEM file is
  tracked.
- `git log --all --full-history -- .env .env.local` returned no history.
- Grep for common secret signatures (private-key blocks, `AKIA…`, `sk_live_…`,
  `ghp_…`, `xox…`) found no matches outside `.git`/`.venv`.
- New review test pins the ignore rules: `tests/unit/test_security_review.py:33-40`.

### 2.4 Credential gaps / residual risks

| ID | Severity | Gap | Evidence / recommendation |
|---|---|---|---|
| C1 | Low | OANDA account id is intentionally visible in `redacted()` and repr | `src/aeigis/config/settings.py:47`, asserted by `tests/unit/test_settings.py:78-81`. It is an identifier, not a secret; avoid putting it in shared reports. |
| C2 | Medium | No enforcement of `.env` file permissions (e.g. `chmod 600`) and no secret manager | `load_dotenv` path only (`src/aeigis/config/settings.py:59-68`). Operator procedure required. |
| C3 | Medium | Credentials live in process env (visible to same-user processes / `/proc`) | Code design; recommend a secret manager or restricted service account before LIVE. |
| C4 | Medium | Actual broker/exchange key scopes are **UNVERIFIED** | No credentials available. Read-only scopes/no-withdrawal must be confirmed at the venue; the code cannot prove key permissions. |
| C5 | Low | CCXT exchange object holds `apiKey`/`secret` in memory | `src/aeigis/adapters/ccxt/adapter.py:71-84`. Repr is safe (`tests/unit/test_ccxt_adapter.py:353-357`); avoid dumping the object. |

---

## 3. Withdrawal permissions

- No withdrawal, transfer, deposit, order-submit, cancel, or position-close code
  exists in `src/aeigis`. Grep for
  `withdraw|transfer|submit_order|create_order|place_order|close_position` finds no
  production implementation.
- The OANDA adapter is read-only: it implements candles, ticker, spec, account,
  positions and open-order **reads** only:
  `src/aeigis/adapters/oanda/adapter.py:127-179`, `:182-208`, `:211-248`,
  `:251-321`. There is no trading method.
- The CCXT adapter is read-only: `get_candles`, `get_ticker`, `get_symbol_spec`,
  `load_markets`: `src/aeigis/adapters/ccxt/adapter.py:123-283`. No order method.
- The forward package is explicitly PAPER-only and a test asserts it contains no
  order-submission path: `tests/unit/test_forward_engine.py:447-465`.
- `.env.example` labels CCXT keys as read-only: `.env.example:10-13`.
- Decision record requires minimum scopes and no withdrawals:
  `DECISIONS.md:19`.

**Caveat:** because `MetaTrader5`/live execution is not implemented, there is no
trading API key in use at all. The no-withdrawal property is therefore true by
absence, not by a verified key-scope enforcement test. It must be re-verified when
execution is added.

---

## 4. MCP no-bypass and risk authority

### 4.1 What is enforced

- Only four MCP tools are exposed: `market_data_get`, `smc_analyze`,
  `risk_evaluate`, `backtest_run` (`src/aeigis/mcp/server.py:57`). There is no
  approve/execute/journal/live tool (`src/aeigis/mcp/server.py:28-34`).
- `risk_evaluate` calls the production `aeigis.risk.engine.evaluate` and marks its
  authority: `src/aeigis/mcp/tools.py:273-285`.
- The risk input schema omits `kill_switch`, approval/override flags and every
  risk-limit field; `extra="forbid"` rejects smuggling:
  `src/aeigis/mcp/schemas.py:42-73`, `:19-20`.
- The tool layer independently rejects forbidden keys and pins the server-owned
  `RiskConfig` and kill switch:
  `src/aeigis/mcp/tools.py:66-89`, `:91-105`, `:275-280`.
- `backtest_run` rejects `risk`, `smc`, `kill_switch`, strategy and risk-limit
  overrides; only account balance and execution-realism settings are accepted:
  `src/aeigis/mcp/tools.py:306-335`, `:91-105`.
- `RiskDecision` is a frozen model (`src/aeigis/risk/models.py:152-172`), and a
  rejected verdict has no parameter that flips it. Tests:
  `tests/unit/test_mcp_no_bypass.py:43-58` (tool set), `:61-66` (schema),
  `:82-89` (override fields), `:91-101` (REJECTED immutable),
  `:104-114` (server kill switch), `:117-134` (backtest cannot lower risk).
- New review test: `tests/unit/test_security_review.py:91-114` proves the response
  config hash always equals the server-owned hash and that `backtest_run` rejects
  a caller-supplied kill switch.

### 4.2 Gaps

| ID | Severity | Gap | Evidence / impact |
|---|---|---|---|
| M1 | **High** | `risk_evaluate` trusts caller-supplied account/market state: `equity`, `balance`, `free_margin`, `open_positions`, `realized_pnl_today/week`, `peak_equity`, `recent_outcomes`, `previous_trade_volume`, `existing_exposure`, `market_data_time`, `data_complete`, `spread`. A caller/AI can understate losses/exposure or backdate freshness and pass checks. | Schema fields: `src/aeigis/mcp/schemas.py:57-73`; passed straight into `RiskRequest`: `src/aeigis/mcp/tools.py:273-280`; request model: `src/aeigis/risk/models.py:41-66`. The engine is authoritative over computation, not input provenance. Fix requires server-side hydration from SQLite/broker state and rejecting caller-supplied state. |
| M2 | Medium | `smc_analyze` and `backtest_run` accept caller-supplied candles/datasets, so analysis/backtest evidence can be produced from fabricated data. | `src/aeigis/mcp/schemas.py:32-38`, `:76-78`; parsing at `src/aeigis/mcp/tools.py:128-144`, `:337-403`. Not an approval path, but evidence must be generated server-side before it is trusted. |
| M3 | Medium | No authentication/authorization on the MCP transport; it relies on local stdio isolation. | `src/aeigis/mcp/server.py:60-87`, `:96-98`. Acceptable only for a local single-user deployment. |
| M4 | Medium | No mode gate inside the MCP server because there is no RESEARCH/PAPER/LIVE switch or live tool. | Absence of mode code; `PROJECT_SPEC.md` §8 requires three modes. |
| M5 | Low | `_env_kill_switch()` is read once at tool construction; changing the env var at runtime does not re-arm/disarm a running server. | `src/aeigis/mcp/tools.py:406-412`, `:448-463`. Restart required; acceptable if documented. |

---

## 5. Authorization boundaries

- The only approval value in the codebase is `RiskDecision.approved`, computed by
  the deterministic risk engine: `src/aeigis/risk/engine.py:667-672`,
  `:694-717`.
- AI-facing inputs cannot set limits, approval, or kill switch (§4 above).
- The forward engine is PAPER-only and has no order path:
  `src/aeigis/forward/engine.py:1-14`, `tests/unit/test_forward_engine.py:447-465`.
- `LIVE` mode, human approval tokens, pre-trade approval UI, duplicate-order
  prevention, broker verification and reconciliation are **UNBUILT**:
  `PROGRESS.md:212`, `DECISIONS.md:66`, `DECISIONS.md:77`, `INTEGRATION.md:14`,
  `INTEGRATION.md:161-166`. No `execution/`, `journal/` or `notify/` package exists
  under `src/aeigis`.

---

## 6. Input validation

- MCP inputs use strict Pydantic models with `extra="forbid"` and ranges:
  `src/aeigis/mcp/schemas.py:19-29` (count `1..5000`), `:42-73`.
- Risk requests validate positive prices/equity, non-negative costs, non-empty
  symbol, aware-UTC timestamps, and enum fields:
  `src/aeigis/risk/models.py:68-121`.
- Risk configuration validates all limit relationships and rejects inconsistent
  configs: `src/aeigis/risk/config.py:150-172`.
- Candle contracts validate OHLC/timestamps; adapters reject unknown symbols and
  malformed numeric values:
  `src/aeigis/adapters/oanda/adapter.py:42-48`, `:96-118`;
  `src/aeigis/adapters/ccxt/adapter.py:89-121`, `:222-283`.
- Dataset construction rejects forming candles, duplicates and misordered series:
  `src/aeigis/backtest/market.py:14-48`.
- **Gap:** caller-supplied `smc_analyze` candle dicts are validated only by the
  `Candle` model; there is no server-side provenance check (M2).

---

## 7. SQL parameterization

- Every user/data **value** is bound with `?` placeholders. Examples:
  candle upsert `src/aeigis/data/store.py:94-109`, `:225-250`; instrument upsert
  `:142-192`; ticker upsert `:347-368`; data-quality insert `:394-423`.
- Dynamic SQL only concatenates **fixed clause strings** and internal identifiers,
  never interpolates values: `src/aeigis/data/store.py:264-284`, `:295-307`,
  `:319-327`, `:373-381`, `:432-445`.
- Forward ledger writes are parameterized throughout:
  `src/aeigis/forward/store.py:237-265`, `:287-325`, `:328-361`, `:364-404`,
  `:407-456`, `:458-543`, `:546-582`, `:585-609`.
- New review test inserts a symbol containing `'; DROP TABLE candles;--` and proves
  it is stored as data and the table survives:
  `tests/unit/test_security_review.py:65-88`.
- **Latent risk:** `ForwardLog._rows(table, session_id, order)` interpolates table
  and order names via f-string: `src/aeigis/forward/store.py:635-640`. All current
  callers pass internal constants (`:642-658`), so it is not exploitable today, but
  it must never receive external input.

A grep for `f"SELECT` / `f"INSERT` / `f"UPDATE"` / `f"DELETE"` found no f-string
that embeds a data value.

---

## 8. Dependency and secret scan

- Runtime dependencies are pinned exactly in `requirements.txt:1-59` and
  `pyproject.toml:11-22`.
- `uv pip check --python .venv/bin/python` → **“Checked 59 packages … All installed
  packages are compatible.”**
- `git ls-files` contains no `.env`/database/key material; repository grep found no
  obvious secret signatures (see §2.3).
- **GAP:** no CVE/SCA scanner (`pip-audit`, `safety`, `osv-scanner`, etc.) is
  installed or was run. A vulnerability scan against the pinned versions is a
  required pre-GO step. This review cannot claim the dependency set is CVE-free.
- **GAP:** `tests/integration/test_oanda_connectivity.py` and the real CCXT smoke
  test perform outbound network calls only when credentials/network are available;
  they skip cleanly otherwise. They are not part of the isolation guarantee.

---

## 9. Security tests added by this review

| Test | Property |
|---|---|
| `tests/unit/test_security_review.py:33-40` | `.env`/`.env.*` ignored, example kept |
| `tests/unit/test_security_review.py:43-57` | secret settings redacted in repr/str/redacted view |
| `tests/unit/test_security_review.py:60-62` | OANDA adapter repr does not leak token |
| `tests/unit/test_security_review.py:65-88` | SQL metacharacters treated as data |
| `tests/unit/test_security_review.py:91-104` | MCP risk config hash is server-owned |
| `tests/unit/test_security_review.py:107-114` | MCP backtest cannot set kill switch |

Full suite after adding these: **443 passed, 5 skipped** (see `GO_NO_GO.md`).

---

## 10. Prioritized security fixes before LIVE

1. **(P0)** Hydrate `risk_evaluate` inputs server-side from persisted state/broker;
   reject caller-supplied equity/P&L/positions/freshness (M1).
2. **(P0)** Persist risk state (daily/weekly loss, consecutive losses, peak equity,
   kill switch) in SQLite and make the kill switch durable and auditable.
3. **(P0)** Build the execution/approval path with human authorization, order
   idempotency and broker verification before any live order (currently absent).
4. **(P1)** Run a real SCA/CVE scan against the pinned dependency set; record
   results.
5. **(P1)** Confirm broker/exchange API keys are read/trade-only, IP-restricted,
   no withdrawal (UNVERIFIED).
6. **(P1)** Add MCP transport authentication/isolation if it is ever exposed beyond
   local stdio (M3).
7. **(P2)** Enforce `.env` permissions / secret-manager procedure (C2).
8. **(P2)** Remove dynamic-identifier f-strings from SQL helpers or assert
   allow-lists (latent risk, §7).
