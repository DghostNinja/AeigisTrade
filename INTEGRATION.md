# INTEGRATION — Hermes / OpenCode + Aeigis MCP (Phase 6)

This document explains how to connect an MCP-capable client (OpenCode, Hermes)
to the Aeigis stdio MCP server and how to install the nine Hermes skills.

The MCP layer is an adapter only. All computation is performed by the
production deterministic engines:

- `aeigis.smc.mtf.analyze` (Phase 3)
- `aeigis.risk.engine.evaluate` (Phase 4)
- `aeigis.backtest.run_backtest` + report/metrics (Phase 5)
- `aeigis.adapters.*` for closed-candle market data (Phase 2)

There is no live execution, no journal write path and no order-approval path in
this phase.

---

## 1. Prerequisites

```bash
# From the repository root
uv pip install --python .venv/bin/python -r requirements.txt
# or, if the package is already installed editable:
uv pip install --python .venv/bin/python "mcp==2.3.0" "mcp-types==2.3.0"
```

The official MCP Python SDK is pinned to `2.3.0` and verified to import on
CPython 3.14.11. The server entry point is:

```bash
.venv/bin/python -m aeigis.mcp
# or, after `pip install -e .`:
.venv/bin/aeigis-mcp
```

Both start a blocking stdio MCP server. Diagnostics go to stderr; protocol
messages go to stdout.

Environment (`.env` is gitignored; secrets are never logged or returned):

```dotenv
# Optional for OANDA market_data_get
OANDA_API_TOKEN=
OANDA_ACCOUNT_ID=
OANDA_API_URL=https://api-fxpractice.oanda.com

# CCXT public market data needs no keys
CCXT_EXCHANGE=binance
CCXT_API_KEY=
CCXT_API_SECRET=

# Safety: when true, every risk_evaluate verdict is REJECTED
AEIGIS_KILL_SWITCH=false

FRESHNESS_MAX_AGE_PERIODS=3
```

---

## 2. OpenCode configuration

Add the server to your OpenCode config (`~/.config/opencode/opencode.jsonc` or a
project-level config). The shape matches the existing local MCP server entries:

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "aeigis": {
      "type": "local",
      "command": [
        "/home/ghost/Test/AeigisTrade/.venv/bin/python",
        "-m",
        "aeigis.mcp"
      ],
      "enabled": true,
      "environment": {
        "AEIGIS_KILL_SWITCH": "false"
      }
    }
  }
}
```

If you installed the console script, `command` can be
`["/home/ghost/Test/AeigisTrade/.venv/bin/aeigis-mcp"]`.

Restart OpenCode after editing the config and confirm the tools appear in the
MCP tool list.

## 3. Hermes configuration

Hermes uses the same MCP stdio contract. Register a local stdio server with the
same command/args (`python -m aeigis.mcp`) in Hermes' MCP server settings. Use
the environment block from above. Field names follow Hermes' MCP client config;
the important parts are:

- transport: stdio / local process
- command: the repository `.venv` Python
- args: `["-m", "aeigis.mcp"]`
- environment: `AEIGIS_KILL_SWITCH`, optional OANDA/CCXT settings

Credentials belong only in the process environment or `.env`; never put them in
prompts, skill files or tool arguments.

---

## 4. MCP tools

| Tool | Purpose | Writes? |
|---|---|---|
| `market_data_get` | Fetch closed candles via the configured adapter and return a freshness report. | Read-only |
| `smc_analyze` | Run H4 bias -> M15 setup -> M5 confirmation and return the full `AnalysisBundle`. | Read-only |
| `risk_evaluate` | Run the independent risk engine and return the authoritative `RiskDecision`. | Read-only |
| `backtest_run` | Run the historical backtester on a dataset and return metrics + JSON/Markdown report. | Read-only |

All tools return structured JSON. Errors are returned as MCP tool errors; the
server never fabricates data or silently drops failures.

### 4.1 Security invariants

- `risk_evaluate` is the **sole approval authority**. It returns `approved`,
  `outcome`, `final_volume`, checks and reasons computed by
  `aeigis.risk.engine.evaluate`.
- No tool exposes `approved`, `force`, `override`, `bypass`, `kill_switch`,
  risk-limit fields or `final_volume` as input. `extra="forbid"` and an explicit
  policy check reject them.
- The kill switch is server-owned (`AEIGIS_KILL_SWITCH`). A caller cannot disarm
  it or set it per request.
- `smc_analyze` and `backtest_run` pin the SMC and risk configuration. Callers
  may supply account/execution-realism settings to `backtest_run`, but cannot
  change strategy or risk rules.
- A REJECTED verdict cannot be turned into an approval by any parameter.

---

## 5. Hermes skill installation

The nine skills live in `hermes-skills/<name>/SKILL.md`:

```text
hermes-skills/
  smc-market-structure/
  smc-order-blocks/
  smc-mtf-analysis/
  smc-entry-execution/
  trading-risk-manager/
  trading-backtesting/
  trading-forward-testing/
  trading-journal/
  trading-performance-review/
```

Copy the directories into the skills directory configured by Hermes (the
layout is `<skills-dir>/<name>/SKILL.md`). Each file has YAML frontmatter with
`name` and a `description` of 60 characters or fewer ending in a period, then
sections for when to use the skill, the MCP tools it calls, procedure, the risk
rule and TODOs.

Unbuilt capabilities are marked TODO and must not be simulated:

- `trading-forward-testing` — Phase 7 paper/forward testing not built.
- `trading-journal` — SQLite/Notion journal not built in Phase 6.
- `trading-performance-review` — journal/forward evidence not available yet.

`trading-backtesting` also notes that dedicated walk-forward and
parameter-sensitivity MCP tools are not exposed yet.

---

## 6. Example tool payloads

### market_data_get

```json
{
  "venue": "CCXT",
  "symbol": "BTC/USDT",
  "timeframe": "M15",
  "count": 200
}
```

### smc_analyze

```json
{
  "symbol": "EUR/USD",
  "venue": "OANDA",
  "as_of": "2026-06-01T12:00:00Z",
  "h4_candles": [{"open_time": "...", "open": "1.1", "high": "1.2", "low": "1.0", "close": "1.15", "volume": 1, "is_closed": true}],
  "m15_candles": [],
  "m5_candles": []
}
```

Candles may omit `symbol`, `venue` and `timeframe`; the tool fills them from the
payload. All structural events still require closed candles.

### risk_evaluate

Send the proposal and account/market inputs only. Do **not** send risk limits or
an approval flag; those fields are rejected.

### backtest_run

```json
{
  "dataset": {
    "dataset_ref": "my-dataset-v1",
    "symbols": [
      {
        "symbol": "EUR/USD",
        "venue": "OANDA",
        "spec": {"tick_size": "0.0001", "tick_value": "10", "currency": "USD", "base_asset": "EUR", "quote_asset": "USD", "specs_verified_at": "2026-05-01T00:00:00Z"},
        "h4": [], "m15": [], "m5": []
      }
    ]
  },
  "config": {
    "initial_balance": "10000",
    "execution": {"slippage_per_side": "0.0001"}
  }
}
```

`config` may only contain `initial_balance` and safe execution-realism fields.
`risk`, `smc`, `kill_switch` and strategy parameters (`reward_multiple`,
`sl_buffer`) are rejected.

---

## 7. Verification

```bash
# Full suite (includes MCP contract, no-bypass and stdio subprocess tests)
.venv/bin/python -m pytest -q

# MCP-only subset
.venv/bin/python -m pytest -q tests/unit/test_mcp_tools.py \
  tests/unit/test_mcp_no_bypass.py \
  tests/unit/test_mcp_server_stdio.py \
  tests/unit/test_hermes_skills.py
```
