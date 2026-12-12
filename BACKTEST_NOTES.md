# BACKTEST_NOTES - Phase 5 weaknesses, limitations and failure cases

This document is deliberately pessimistic. A backtest that runs is not evidence
of an edge. Phase 5 reuses the production SMC coordinator and risk engine, but
the *simulation environment* is still an approximation.

## 1. What is implemented

- Chronological M5-close loop over H4/M15/M5 series. At each close the
  production `aeigis.smc.mtf.analyze` runs with `as_of=<closed candle close>`,
  so the SMC closed-candle gate is the only source of decisions.
- Confirmed setups become proposals (entry = latest closed M5 close, stop beyond
  the M15 order block, target = configured reward multiple of raw risk).
- Every proposal goes through the production `aeigis.risk.engine.evaluate`.
  Execution is simulated **only** for approved decisions.
- Spread, adverse slippage, commission, overnight swap/funding, SL/TP
  execution, intrabar high/low resolution, a configurable tie-break, gap
  handling, optional partial fills, balance/equity/floating P&L and
  multi-symbol concurrency/exposure limits.
- Chronological train/validation/test split, walk-forward windows, a
  parameter-sensitivity runner (selection on train or validation only), full
  metrics with breakdowns, a long-only buy-and-hold baseline, and deterministic
  JSON + Markdown reports with config/code/git/data metadata.
- Session and regime tagging.

## 2. Fill model assumptions and weaknesses

- Candles are treated as **mid** prices. There is no bid/ask series or order
  book. Spread is a constant per symbol for the whole run.
- Every fill is adjusted adversarially by `spread/2 + slippage`. This matches
  the risk engine's round-trip cost model, but real fills vary by size, time,
  venue and volatility.
- Intrabar path is unknown. We only know M5 open/high/low/close. If both stop
  and target are inside one M5 bar the default tie-break is `SL_FIRST`
  (worst case); `TP_FIRST` is optimistic and should not be used for evidence.
- A gap through the stop fills at the candle open (worse than the stop). A
  favorable gap through the target receives **no gap credit** (fills at the
  target), which is conservative but still not a real limit-order simulation.
- Commission is per-lot per side. Swap/funding is modelled deterministically:
  per-lot/day swaps are charged once per configured rollover boundary crossed,
  and an optional annualized funding rate is applied pro rata to notional over
  the holding period. Unconfigured instruments default to zero. Financing,
  borrow costs, taxes and broker minimum-stop-distance rules are still **not**
  modelled and must be added before trusting long-horizon or leveraged results.
- Partial fills are simplified to a single fraction of the approved volume,
  rounded down to the volume step; the remainder is treated as cancelled. There
  is no queue position, partial re-fill, requote or latency model.

## 3. Strategy/execution interaction limitations

- Entry happens at the close of the M5 candle on which confirmation first
  becomes true. There is no signal-to-order latency and no intrabar entry.
- A setup is evaluated once. Risk-rejected setups are not retried if a slot
  later frees up, and filled setups are not re-entered. This is conservative
  and avoids duplicate proposals, but it differs from a live re-proposal policy.
- No pyramiding, averaging down, trailing stops, break-even moves or partial
  take-profits are simulated. The risk engine forbids averaging down; the
  backtester does not implement the others.
- The SMC engine is recomputed over the full history on every M5 close. That is
  deterministic and lookahead-safe, but O(n²)-ish and not representative of
  production latency or streaming state.
- The M15 order block is used directly for the stop. If the entry is already
  deep inside the zone, raw risk can be very small and the risk engine may
  reject on effective R:R after spread/slippage.

## 4. Data and anti-lookahead

- Datasets must contain **closed** candles only. Forming candles are rejected at
  construction time.
- `closed_candles()` inside the SMC engine is the actual lookahead boundary.
  Tests confirm that truncating future candles or replacing them with extreme
  values leaves all decisions up to the cutoff unchanged.
- Candle alignment is whatever the caller supplies; the backtester validates
  symbol, venue, timeframe, closed status, ordering and duplicates, but does
  not re-anchor timestamps to a broker session calendar.
- Missing bars are allowed. A symbol is simply not evaluated at a timestamp
  where it has no closed M5 candle. Large gaps can therefore hide liquidity
  events and unrealistic overnight moves.
- External events (news, halts, dividends, exchange outages) are not modelled.
- Survivorship bias and instrument listing changes are the caller's
  responsibility when assembling datasets.

## 5. Account, equity and end-of-data handling

- Balance is reduced by entry commission, then by exit commission and added
  gross P&L on exit. Floating P&L marks open trades at the latest known close
  but does not reserve future exit commission.
- Risk limits (daily loss, weekly loss, drawdown, consecutive losses, exposure,
  concurrency) are fed the running account state at each proposal.
- `max_concurrent_positions` and exposure are enforced by the risk engine over
  the whole equity curve; if three symbols confirm simultaneously, the third is
  rejected in deterministic symbol order.
- **Open positions are force-liquidated at the end of the dataset** (with costs)
  so every trade has a realised outcome. This is a reporting artifact and can
  turn a winner into a loser if the data ends immediately after entry. Treat
  `END_OF_DATA` exits separately when interpreting results.
- If equity reaches zero or below, new proposals are skipped. No margin call,
  stop-out or liquidation engine is simulated.
- Swap/funding accrual is included when configured, and floating equity marks
  account for it. Leverage liquidation is still not simulated, so leveraged
  crypto/futures results remain optimistic when the venue's margin model binds.

## 6. Splits, walk-forward and parameter sensitivity

- Chronological splits are based on unique M5 close timestamps. Periods are
  contiguous and non-overlapping.
- Split slices are **self-contained**: they do not prepend warm-up history from
  before the window. A validation/test segment can therefore miss setups whose
  swings/BOS formed earlier. This understates signal counts at segment starts.
  A warm-up window should be added before using these results for decisions.
- Walk-forward windows are rolling and can overlap in train/test depending on
  `step`; non-overlap is the caller's responsibility when configuring sizes.
- Parameter sensitivity runs a deterministic Cartesian grid and selects on
  train (default) or validation only. The test slice is evaluated once for the
  selected candidate and is never used for selection.
- Selection by a single metric is prone to overfitting. There is no multiple-
  testing correction, no statistical significance test, and no stability check
  across walk-forward folds yet. A high train score is not evidence of an edge.
- Ties in the score select the first candidate in sorted-grid order.

## 7. Metrics interpretation

- `net_pnl` includes spread, slippage, commission and configured swap/funding.
  `net_after_swap` is reported explicitly, and swap/funding costs are broken out
  separately. Gross profit/loss are computed from net trade P&L, not raw price
  movement.
- Win rate counts wins over **all** trades; breakeven trades are included in
  the denominator and reported separately.
- Profit factor is `None` when there are no losing trades (infinite in theory);
  the Markdown report prints `n/a`. Do not treat this as a real number.
- Average R uses the planned monetary risk including entry/exit commission and
  spread/slippage. It is not comparable across symbols with different sizing.
- Sharpe and Sortino are computed from per-trade returns
  (`net_pnl / equity_at_entry`) and are **not annualised**. They will differ
  from daily/equity-curve conventions used elsewhere.
- Max drawdown is computed from the full equity curve (including floating P&L),
  while per-breakdown drawdown uses the cumulative net P&L of that subset from
  zero. Breakdown drawdowns are therefore relative, not account-level.
- The baseline is long-only buy-and-hold using M5 closes, ignoring costs and
  risk. It is a drift reference, not a tradable benchmark.
- Session windows are coarse fixed UTC buckets (Asia 00-08, London 08-13,
  New York 13-21, off-hours 21-24) and ignore DST/broker conventions.
- The regime tag uses the H4 trend (up/down/ranging) at entry; it is not a
  volatility regime and does not detect regime transitions intrabar.

## 8. Known failure cases / red flags

- A dataset with fewer than one closed H4/M15/M5 candle at a decision time is
  skipped silently (no trade, no rejection record).
- A partial fill whose rounded volume is below the contract minimum produces no
  trade and no rejection record.
- Very wide spreads or small order-block risk can make every proposal fail the
  risk engine's effective R:R; a zero-trade report is a valid outcome.
- Gaps are filled from the first available M5 open; an intrabar gap-and-reverse
  path is not reconstructed.
- Report determinism assumes the same code, config, dataset and injected
  code/git metadata. Git commit detection can differ before/after committing;
  pass explicit values for golden runs.
- No live execution, order routing, UI, forward testing, Notion sync or
  credential handling is implemented in this phase.

## 9. Recommended next steps before treating results as evidence

1. Add broker minimum-stop-distance constraints and spec-freshness checks.
2. Add a warm-up window to split/walk-forward slices.
3. Model latency and a small order-book/liquidity impact, at least for crypto.
4. Add walk-forward stability statistics and multiple-testing correction.
5. Compare multiple strategy versions on identical out-of-sample folds.
6. Reconcile a sample of simulated fills against forward/paper-test fills.
7. Keep human review and the risk engine in front of every live decision.
