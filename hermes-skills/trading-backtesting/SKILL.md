---
name: trading-backtesting
description: Run backtests and interpret deterministic metrics.
---

# Trading Backtesting

Run the deterministic historical backtester and explain its metrics, costs and
reproducibility metadata without overstating the evidence.

## When to use

- The user asks how the strategy behaved on historical data.
- You need metrics such as win rate, profit factor, expectancy, max drawdown or
  per-symbol/timeframe/session/regime breakdowns.
- You need a reproducible report reference.

## MCP tools

- `market_data_get` - fetch closed historical candles for the dataset.
- `backtest_run` - run the production backtester on a dataset and return
  metrics plus a JSON/Markdown report.

## Procedure

1. Build the dataset from closed candles and the verified symbol spec.
2. Call `backtest_run` with the dataset and, if needed, account/execution
   realism settings only.
3. Report the headline metrics, the baseline comparison and the rejected-trade
   ledger. Costs are included.
4. State that a profitable backtest alone is not evidence of future profit.
5. Keep the report's config hashes, data period and dataset reference.

## Risk rule

Risk is enforced deterministically inside the backtester by the same risk
engine used in production. Never bypass it and never edit or re-run with risk
limits changed through MCP; strategy and risk configuration are server-owned.

## TODO

- Dedicated walk-forward and parameter-sensitivity MCP tools are not built in
  Phase 6. Do not fabricate out-of-sample claims.
