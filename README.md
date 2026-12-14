# Aeigis

A deterministic, evidence-first Smart Money Concepts (SMC) trading system for forex and crypto. It reads market structure, proposes trades with a full plan, enforces an independent risk engine, backtests, records forward paper evidence, and shows it all on a live dashboard with Telegram alerts.

The point of Aeigis is to cut your screen time: it does the technical analysis and hands you a ready-to-review plan. You decide and execute.

**This is research and analysis software. It is not a money printer, it is not financial advice, and past or paper results do not guarantee profit.**

## What it is and what it is not

What it is:
- A live SMC analyser that watches a watchlist and messages you a concrete trade plan (direction, entry, stop, target, size, risk, R:R) when a setup forms.
- A paper-evidence recorder that logs every decision (trade / no-trade / rejected, and why) so a real track record builds over weeks.
- A backtesting engine and a read-only dashboard to review everything.
- A deterministic, fully tested, dependency-scanned codebase with an independent risk engine that cannot be bypassed.

What it is not:
- It is not a proven profitable system. Backtests over recent Deriv data produce very few trades and are roughly breakeven. Treat it as an analyser and a paper-evidence tool, not a validated money-maker.
- It does not place real orders. Live execution is deliberately not wired (verdict remains NO-GO).
- It does not promise "more wins than losses". At a 1:3 reward-to-risk target you can profit while winning fewer than half your trades, but no result here proves any edge.

## Status

- Operational (research / paper): SMC engine (H4 bias, M15 setup, M5 confirmation), risk engine, backtester, forward paper evidence recorder, live analyst alerts, dashboard, and MCP server, all on Deriv live market data.
- Not available: live order execution and broker reconciliation. The system stays in analysis / paper mode by design until there is real evidence and a signed go decision. See `docs/GO_NO_GO.md`.

## The strategy (TCR)

The core model is TCR, Trend Continuation and Reversal, driven by a multi-timeframe SMC pipeline:

- H4 bias: bullish, bearish, or neutral (never forced).
- M15 setup: a break of structure aligned with the H4 bias plus the originating order block (fresh and unmitigated, from a displacement move).
- M5 confirmation: price returns to the zone and prints a directional reaction candle before entry.
- Target: 1:3 reward-to-risk, stop at structure.
- Session filter: London and New York hours.

The full personal playbook is in `docs/TRADER_PLAYBOOK_TCR.md`. Strategy presets let you trade strictness against frequency:

| Preset | Behavior |
|---|---|
| `tcr` | Strict: every playbook rule required (sweep, inducement, FVG in the order block, premium/discount). Very selective, almost never fires. |
| `tcr_tuned` | The working profile: keeps FVG-or-premium confluence and SPD, relaxes sweep and inducement, wider London/NY windows, realistic retest, 1:3. Used by the live analyser and recorder. |
| `baseline` | Core SMC only: H4 bias + BOS + order-block retest, 1:3, session filter, no stacked quality gates. |
| `legacy` | Pre-TCR engine, for reproducing older research. |

## Requirements

- Python 3.14 and a virtual environment.
- A Deriv account (market data only; a free demo works). Deriv provides forex and crypto candles.

## Setup

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

The default core install excludes `ccxt` and `orjson` (avoids a known orjson CVE). CCXT is an optional extra: `pip install -e '.[ccxt]'`.

Fill `.env` (never commit it, it is gitignored):

```bash
DERIV_API_TOKEN=            # Deriv API token (market data)
DERIV_APP_ID=               # Deriv app id
DERIV_DEMO=true

TELEGRAM_BOT_TOKEN=         # for phone alerts
TELEGRAM_CHAT_ID=

AEIGIS_WATCHLIST=frxEURGBP,frxGBPUSD,frxUSDCAD,cryBTCUSD
AEIGIS_RISK_PCT=1.5
AEIGIS_ACCOUNT_BALANCE=10000
AEIGIS_ALERT_INTERVAL=300
```

## Daily use (the three things that run)

Everything reads live Deriv data and needs no broker execution login.

1. Analyser alerts to your phone (Telegram):

```bash
.venv/bin/python -m aeigis.analyst --preset tradeable --interval 300
```

When a valid setup forms you get a Telegram message with the full plan and a link to the chart. `--once` for one scan, `--symbol frxEURUSD` for one instrument, `--dry-run` to preview without sending. Alerts are de-duplicated and respect market hours and candle freshness.

2. Paper evidence recorder (builds your track record):

```bash
.venv/bin/python -m aeigis.evidence --preset tradeable --interval 300
```

Records every scan decision and paper-tracks setups to TP/SL in `data/evidence.db`. Show a summary any time:

```bash
.venv/bin/python -m aeigis.evidence --report
```

3. Live dashboard (charts, SMC overlays, evidence, backtests):

```bash
.venv/bin/python -m aeigis.dashboard.cli --serve --host 0.0.0.0 --port 8787 --db data/paper3d.db
```

Open `http://127.0.0.1:8787/`. It shows live candles with SMC structure, an Evidence panel (read from `data/evidence.db`), and a TCR backtest panel (read from `reports/tcr_backtest_*.json`). To view on your phone, expose it with a tunnel:

```bash
cloudflared tunnel --url http://127.0.0.1:8787
```

That prints a public https URL. Quick tunnels are temporary (the URL changes and drops over time); a named Cloudflare tunnel gives a permanent link.

You trade the confirmed plays yourself. Aeigis hands you the plan and the evidence; it does not click buy.

## Backtesting

```bash
.venv/bin/python -m aeigis.backtest --preset baseline --days 90 --step 3 --report-dir reports
```

Writes `reports/tcr_backtest_<timestamp>.json` (shown in the dashboard panel) and prints trades, win rate, profit factor, average R, net P&L, and per-symbol breakdown. `--step` samples every Nth M5 close (higher is faster). Runs are compute heavy; expect minutes.

## MCP server (optional, for AI integration)

```bash
python -m aeigis.mcp
```

Tools: `market_data_get`, `smc_analyze`, `risk_evaluate`, `backtest_run`. The `risk_evaluate` verdict is final and cannot be overridden by any argument.

## Architecture

```
src/aeigis/
  contracts/   typed market/account data, UTC enforced
  adapters/    Deriv (market data) and optional CCXT adapters behind one interface
  data/        store, validation, freshness
  smc/         structure, order blocks, bias, confirmation, multi-timeframe, TCR gates
  risk/        independent risk engine, structured decisions
  backtest/    bar-by-bar simulation, execution model, metrics, TCR runner
  forward/     paper trading, forward journal
  evidence/    continuous forward paper evidence recorder (data/evidence.db)
  analyst/     live watchlist monitor + Telegram plan alerts
  dashboard/   read-only server, charts, evidence + backtest panels
  context/     economic calendar, crypto breadth
  mcp/         MCP server
```

## Testing

```bash
.venv/bin/python -m pytest
```

Deterministic SMC, risk rejection and sizing, backtest fills and metrics, evidence recording, dashboard loaders, analyst formatting, and MCP contracts. Dependency scan: `python scripts/cve_scan.py` (core has zero known CVEs). Optional CCXT and network tests skip cleanly when unavailable.

## Configuration reference

- `DERIV_API_TOKEN`, `DERIV_APP_ID`, `DERIV_DEMO`: Deriv market data.
- `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`: phone alerts.
- `AEIGIS_WATCHLIST`: comma list of Deriv symbols, optional `id=Display` names. Gold (`frxXAUUSD`) is not in the default set: it lost on two independent 180 day windows (PF 0.59 and 0.70), so it is excluded until it earns a place back.
- `AEIGIS_RISK_PCT`, `AEIGIS_ACCOUNT_BALANCE`, `AEIGIS_ALERT_INTERVAL`.
- `AEIGIS_SMC_PRESET`: strategy preset used by the live analyst (default `tradeable`). One preset name maps to one full config through `BacktestConfig.for_preset`, so alerts, evidence and backtests cannot drift apart. `AEIGIS_REWARD_MULTIPLE` unset means "use the preset's target"; set it to override.
- `AEIGIS_EVIDENCE_DB`: path to the evidence database (default `data/evidence.db`).

## Known limitations

- No live execution, idempotency, or broker reconciliation. Analysis and paper only.
- Risk state and kill switch are not persisted across restarts.
- Backtests over recent Deriv data are very selective and roughly breakeven; they are not proof of an edge.
- Deriv is a market-data source here; it is not used as the execution venue.

## About

Built by iPsalmy. The trading methodology in `docs/TRADER_PLAYBOOK_TCR.md` is the author's own.

If you are considering using or reselling this software: keep every disclaimer above intact, understand it does not guarantee profit, and note that credentials and broker access are the operator's own responsibility.
