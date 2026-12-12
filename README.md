# Aeigis

A deterministic, evidence-first research system for Smart Money Concepts (SMC) trading across forex and crypto markets. It analyzes market structure, proposes trades, enforces risk, backtests strategies, and runs paper trading. An AI layer can read and explain results through an MCP server, but it cannot bypass or override the risk engine.

This is research software. It is not a money printer and it is not financial advice.

## Status: NO-GO for live trading

Do not connect this system to real capital. As of the Phase 8 review (see `docs/GO_NO_GO.md`), the honest verdict is NO-GO. Live order execution, human approval, monitoring and alerts, a persisted risk state, durable reconciliation, and multi-week forward evidence are not built yet. There are also open security and risk gaps documented in `docs/SECURITY_REVIEW.md` and `docs/RISK_LIMIT_VERIFICATION.md`. Paper and backtest modes are the only supported modes.

## What it does

- Builds a deterministic SMC engine. Multi-timeframe: H4 bias, M15 break of structure and order blocks, M5 entry confirmation. Closed candles only, no repainting, no lookahead.
- Runs an independent risk engine. Position sizing from real contract specs, mandatory stop loss, risk-to-reward checks, daily and weekly loss limits, exposure and correlation limits, drawdown, margin, session filters, and a kill switch. The risk verdict is final.
- Backtests over historical data with realistic spread, commission, slippage, gap handling, and a full metrics suite including walk-forward and out-of-sample splits.
- Forward tests in paper mode over live market data. Records every valid signal, rejected setup, entry, exit, and missed opportunity to SQLite. Compares forward results against backtest expectations and flags behavior drift.
- Exposes the engines through an MCP server so an AI assistant can analyze markets and explain decisions without touching the deterministic logic.

## Architecture

```
src/aeigis/
  contracts/   typed market and account data (candles, ticker, symbols, orders), UTC enforced
  adapters/    OANDA v20 REST and CCXT adapters behind one interface, with retry and backoff
  data/        SQLite store, validation, and freshness checks
  smc/         deterministic market structure, order blocks, bias, confirmation, multi-timeframe
  risk/        independent risk engine and structured risk decisions
  backtest/    bar-by-bar simulation, execution model, metrics, walk-forward splits, reports
  forward/     paper trading, forward journal, divergence and drift detection
  context/     economic calendar, curated explanations and crypto breadth
  dashboard/   read only self contained HTML journal and market-context panels
  analyst/     live watchlist monitor, Telegram plan alerts, alert de-duplication
  mcp/         MCP server exposing the engines as tools
  config/      environment driven settings, secrets redacted
```

MT5 is deferred. The MetaTrader5 terminal and Python package are Windows only, and a Wine bridge is fragile for real capital. All adapters sit behind one interface so an MT5 backend can be added later without touching the engines.

## Requirements

- Python 3.14
- A virtual environment (the repo was developed with uv on CPython 3.14.11)

## Setup

```
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

The default (`core`) install does not include `ccxt` or `orjson`. CCXT support is
an optional extra that pulls both:

```
pip install -e '.[ccxt]'
# or: pip install -r requirements.txt -r requirements-ccxt.txt
```

Without the extra, the core imports and runs normally; requesting a CCXT venue
raises a clear install hint.

Edit `.env` and fill in what you need. For crypto public data you need no keys. For OANDA you need a practice account token.

```
OANDA_API_TOKEN=
OANDA_ACCOUNT_ID=
OANDA_API_URL=https://api-fxpractice.oanda.com
CCXT_EXCHANGE=binance
AEIGIS_DB_PATH=data/aeigis_research.db
```

Never commit `.env`. It is gitignored and is the only place credentials belong.

## Usage

Run the test suite:

```
.venv/bin/python -m pytest
```

Start the MCP server (stdio):

```
python -m aeigis.mcp
# or
aeigis-mcp
```

The backtest and forward engines are used through the `aeigis.backtest` and `aeigis.forward` APIs, and through the `backtest_run` MCP tool. See `INTEGRATION.md` for the MCP connection snippet.

Build the read only dashboard from the local journal and report JSON:

```
.venv/bin/python -m aeigis.dashboard --db data/paper3d.db --out dashboard.html
```

It writes one self contained `dashboard.html` and never places orders. Add
`--fetch` to pull the live economic calendar and crypto heatmap first. You can
also run `.venv/bin/python -m aeigis.context collect --db data/paper3d.db`
directly.

For a live browser dashboard backed by fresh reads, run the small stdlib server:

```
.venv/bin/python -m aeigis.dashboard --serve --db data/paper3d.db --port 8765
```

Open `http://127.0.0.1:8765/`. The page fetches `/api/overview`,
`/api/trades`, `/api/setups`, `/api/calendar`, `/api/heatmap` and
`/api/candles` on load and refreshes them on an interval. Source reads are
cached in memory for 25 seconds and fall back to the last good value when a
source is down. Credentials stay in the server process. See
`src/aeigis/dashboard/README.md` for options.

## Analyst watchlist alerts (research/paper only)

`aeigis.analyst` monitors live Deriv closed candles, runs the exact production
H4/M15/M5 SMC pipeline and risk engine, and sends a ready-to-review trade plan
to Telegram. It never places or approves an order.

Configure `.env`:

```
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
AEIGIS_WATCHLIST=frxEURUSD,frxGBPUSD,frxUSDJPY,frxXAUUSD,cryBTCUSD,cryETHUSD
AEIGIS_RISK_PCT=1.0
AEIGIS_ACCOUNT_BALANCE=10000
AEIGIS_ALERT_INTERVAL=300
AEIGIS_DASHBOARD_BASE=http://127.0.0.1:8787
```

Watchlist entries may carry display names with `=`:
`AEIGIS_WATCHLIST=frxEURUSD=EUR/USD,cryBTCUSD=Bitcoin`. The existing
`DERIV_API_TOKEN` and `DERIV_APP_ID` variables are used for market data.
Alerts are de-duplicated by symbol, timeframe and setup id and persisted under
`data/analyst_state`. Each delivered plan is appended to the forward paper
journal as a signal, never as an executed trade.

Run one cycle, restrict to one symbol, run continuously, or preview without
sending:

```
python -m aeigis.analyst --once
python -m aeigis.analyst --once --symbol frxEURUSD
python -m aeigis.analyst --interval 300
python -m aeigis.analyst --once --dry-run
python -m aeigis.analyst --once --no-send
```

`--dry-run` prints the formatted Telegram message to stdout and makes no
Telegram request. `--no-send` runs analysis and journaling without printing or
sending. A missing or stale market feed is logged and skipped; the loop keeps
running.


## MCP tools

- `market_data_get` closed candles with a freshness report
- `smc_analyze` H4 bias, M15 setup, M5 confirmation
- `risk_evaluate` the authoritative risk decision
- `backtest_run` run a backtest and return metrics and a report

`risk_evaluate` is the only approval authority. Its schema omits the kill switch, approval flags, and all risk limit fields, so a caller cannot smuggle in a decision or disarm the kill switch. A rejected verdict cannot be changed by any parameter. There is no tool that approves, executes, or overrides a trade.

## Hermes skills

The `hermes-skills/` folder contains assistant skill definitions that use the MCP tools: `smc-market-structure`, `smc-order-blocks`, `smc-mtf-analysis`, `smc-entry-execution`, `trading-risk-manager`, `trading-backtesting`, `trading-forward-testing`, `trading-journal`, `trading-performance-review`. Each states the rule that risk is enforced deterministically and never bypassed. Capabilities that are not built yet are marked TODO, not faked.

## Documentation

- `docs/GO_NO_GO.md` live-readiness verdict and the path to GO
- `docs/SECURITY_REVIEW.md` credential handling, no-bypass, and gaps found
- `docs/RISK_LIMIT_VERIFICATION.md` every risk rule mapped to code and a test
- `docs/RECOVERY_VERIFICATION.md` restart, recovery, idempotency
- `docs/EVIDENCE_REVIEW.md` what evidence exists, with a limited real-data sample
- `docs/LIVE_READINESS_CHECKLIST.md` go-live checklist
- `ARCHITECTURE.md`, `IMPLEMENTATION_PLAN.md`, `DECISIONS.md`, `PROGRESS.md`, `BACKTEST_NOTES.md`, `INTEGRATION.md`

## Known limitations

- No live execution, order idempotency, or broker reconciliation yet.
- Risk state and the kill switch are not persisted across restarts.
- Funding and swap costs are not modeled.
- The correlation check is inert by default and the session filter defaults to 24/7.
- The crypto taker fee rate is stored in the commission field, which understates crypto costs.
- The MCP risk tool trusts caller supplied account state, so input provenance is not verified yet.
- The sample real-data backtest is small. Backtests are not proof of profitability.

## Testing

```
.venv/bin/python -m pytest
```

The suite covers deterministic SMC calculations, risk rejection and sizing paths, backtest fills and metrics, forward paper records and drift detection, MCP tool contracts and the no-bypass rule, and the review checks. Live OANDA tests skip when no token is set. Live crypto tests skip on network errors rather than fail.

## Author

Created by iPsalmy.
