# Forward Paper-Trading Report - Deriv Live Market Data

**Generated:** 2026-12-10T23:23:12.408657+00:00  
**Classification:** PAPER / read-only / limited-sample  
**Mode:** PAPER (market data only; no orders)  
**Session:** `paper-deriv:20261210T232000Z:c9ed83edc732`

> Limited-sample forward evidence only. This is NOT proof of profitability, edge, or future performance. No orders were placed; Deriv supplied market data only. Forward and backtest use the same production pipeline over the same window, so the comparison is a path-consistency check, not an independent out-of-sample test.

## Symbols and history depth

| Symbol | Timeframe | Bars | First open (UTC) | Last open (UTC) | Span (days) | Volume=0 | Alignment FAILs | Candle FAILs | Gaps |
|---|---|---:|---|---|---:|---:|---:|---:|---:|
| BTC/USD | H4 | 257 | 2026-10-29T00:00:00+00:00 | 2026-12-10T16:00:00+00:00 | 42.667 | 257 | 0 | 0 | 0 |
| BTC/USD | M15 | 587 | 2026-12-04T20:30:00+00:00 | 2026-12-10T23:00:00+00:00 | 6.104 | 587 | 0 | 0 | 0 |
| BTC/USD | M5 | 863 | 2026-12-07T23:25:00+00:00 | 2026-12-10T23:15:00+00:00 | 2.993 | 863 | 0 | 0 | 0 |
| ETH/USD | H4 | 257 | 2026-10-29T00:00:00+00:00 | 2026-12-10T16:00:00+00:00 | 42.667 | 257 | 0 | 0 | 0 |
| ETH/USD | M15 | 587 | 2026-12-04T20:30:00+00:00 | 2026-12-10T23:00:00+00:00 | 6.104 | 587 | 0 | 0 | 0 |
| ETH/USD | M5 | 863 | 2026-12-07T23:25:00+00:00 | 2026-12-10T23:15:00+00:00 | 2.993 | 863 | 0 | 0 | 0 |
| EUR/USD | H4 | 185 | 2026-10-29T00:00:00+00:00 | 2026-12-10T16:00:00+00:00 | 42.667 | 185 | 0 | 0 | 6 |
| EUR/USD | M15 | 383 | 2026-12-04T20:30:00+00:00 | 2026-12-10T23:00:00+00:00 | 6.104 | 383 | 0 | 0 | 1 |
| EUR/USD | M5 | 863 | 2026-12-07T23:25:00+00:00 | 2026-12-10T23:15:00+00:00 | 2.993 | 863 | 0 | 0 | 0 |

> The table above reports the depth actually fetched from Deriv. The chronological replay uses only the common M5 overlap shown below, with pre-window H4/M15 bars serving as warm-up (they are not traded).

The decision window is the common M5 overlap: `2026-12-07T23:25:00+00:00` to `2026-12-10T23:20:00+00:00`. H4/M15 history before that window is retained only as warm-up.

Replayed M5 decision bars per symbol: BTC/USD=863, ETH/USD=863, EUR/USD=863.

## Paper-session metrics (limited sample)

| Metric | Value |
|---|---:|
| Trades | 1 |
| Wins / losses / breakeven | 0 / 1 / 0 |
| Win rate | 0.0000 |
| Profit factor | 0.0000 |
| Net P&L | -48.5119726 |
| Expectancy per trade | -48.5119726 |
| Average R | -1.0000 |
| Max drawdown | 71.8166163 (0.7165%) |
| Net return | -0.4851% |
| Total costs | 0.3240926 |
| Final equity | 9951.4880274 |
| Signals / decisions / missed | 2 / 2 / 1 |
| Evaluations recorded | 2589 |

## Forward vs backtest (same window, same production pipeline)

| Metric | Forward paper | Backtest | Divergence |
|---|---:|---:|---:|
| Trades | 1 | 1 | 0 |
| Win rate | 0.0000 | 0.0000 | 0.0000 |
| Avg R | -1.0000 | -1.0000 | 0.0000 |
| Net P&L | -48.5119726 | -48.5119726 | 0E-7 |

- Diverged: **False**
- Config hash match: **True**
- Data period match: **True**

## Volume note

Deriv candles carry no volume (all fetched bars have volume=0). SMC and risk never read volume; per-candle validation treats zero volume as non-negative. Expected market-closure gaps (e.g. FX weekends) are reported by the calendar gap check and are not filled or fabricated.

- Candles checked: 4845
- Candles with volume=0: 4845
- Per-candle validation failures: 0

## Signals, decisions and trades

| Time | Symbol | Side | Entry | Stop | Target | Risk outcome |
|---|---|---|---:|---:|---:|---|
| 2026-12-08T09:15:00+00:00 | BTC/USD | LONG | 47745.313 | 47374.637 | 48672.0030 | APPROVED |
| 2026-12-09T03:45:00+00:00 | ETH/USD | SHORT | 1412.795 | 1417.165 | 1401.8700 | REJECTED |

| Symbol | Side | Entry time | Exit time | Exit | Volume | Net P&L | R |
|---|---|---|---|---|---:|---:|---:|
| BTC/USD | LONG | 2026-12-08T09:15:00+00:00 | 2026-12-08T10:10:00+00:00 | SL | 0.13 | -48.5119726 | -1.0 |

### Rejected / missed setups

- `2026-12-09T03:45:00+00:00` **ETH/USD** - REJECTED_BY_RISK: size_increase_after_losses: new volume 10.05 vs previous 0.13 after a loss

## Known limitations observed in this run

- Deriv options spreads were wide in this window (EUR/USD ~0.0007, BTC/USD ~3.7, ETH/USD ~0.58). Every EUR/USD setup failed the production minimum effective R:R of 2.0; this is a real cost finding, not a data or runner failure.
- The production `size_increase_after_losses` guard compares raw volume across instruments. It rejected one ETH/USD setup because the previous trade's 0.13 BTC units were smaller than 10.28 ETH units. The rejection is journaled as-is; it is a pre-existing cross-symbol sizing limitation.
- The spread is a single live bid/ask sample per symbol applied to the whole replay; historical spread variation is not modeled.
- Deriv options have no separate per-lot commission exposed here, so explicit commission is zero and the live spread is the modeled venue cost.

## Interpretation guardrails

- The sample is far too small for statistical inference; treat every ratio as descriptive.
- Costs use the live bid/ask spread sampled once per symbol plus a small fixed slippage; they are not a full transaction-cost model.
- Deriv options contracts are not spot lots. Paper fills are normalized price-unit simulations using `tick_value / tick_size`; they are not broker order sizing.
- Forward and backtest share the same code and data here, so an exact match validates the paper path, not the strategy's profitability.

