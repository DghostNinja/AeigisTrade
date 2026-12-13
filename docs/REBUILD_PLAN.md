# Aeigis Rebuild Plan (validatable auto-trade-taker)

Goal: turn the current analyser into a system that can be **validated** (real trade sample, walk-forward)
and then **confirm its own analysis by taking trades automatically** (paper first, live later).

The analyser (alerts + paper evidence) keeps running throughout, gathering live proof in parallel.

## Why a rebuild is needed

Recent 90 day backtests produced only 1 to 6 trades, roughly breakeven. Two blockers:
1. The strategy is very selective (H4 bias + BOS + fresh OB + strict confluence + rare M5 retest).
2. The risk engine rejects most of the few setups (progressive size-increase-after-loss lock, tight daily loss),
   so almost nothing gets placed over a long window.

A system that places 1 to 4 trades a quarter cannot be validated or sold as "proven." We need frequency we can measure.

## Success criteria (honest)

- Enough trades to measure: target roughly 50 to 300 trades over 6 to 12 months.
- At 1:3 reward-to-risk, win rate above ~25 percent is profitable; report win rate, profit factor, avg R, max DD, net.
- Positive expectancy out-of-sample in a walk-forward (not just in-sample).
- No lookahead, deterministic, CVE-clean, all tests green at every phase.

## Phases

### Phase 1: Tradeable frequency (in progress)
- Add a simple fixed-fractional risk mode for backtesting: percent of equity per trade, per-trade stop,
  a daily loss limit that resets at the UTC day boundary, a martingale-only guard (block a genuine size
  increase after losses, with a tolerance), and a max concurrent positions cap. No progressive lock.
- Add a higher-frequency entry preset ("tradeable"): core SMC (H4 bias + BOS + fresh order block), entry on a
  practical retest within a wide London/NY window with displacement, 1:3, session filter, no stacked gates.
- Validate: 90 day backtest should produce tens of trades, not 1 to 4.
- Exit criteria: trade count in the tens over 90 days, and the pipeline can be extended to walk-forward.

### Phase 2: Walk-forward validation
- Build a walk-forward runner over 6 to 12 months with in-sample / out-of-sample splits.
- Report per-fold and aggregate: trades, win rate, profit factor, avg R, net, max drawdown.
- Only a positive out-of-sample expectancy counts as evidence. If negative, tune once, then report honestly.

### Phase 3: Auto-trade-taker (paper) hardening
- The recorder already paper-takes confirmed setups. Harden it: every taken paper trade is linked to the
  analysis that produced it, with outcome, so the two confirm each other.
- Surface confirmation on the dashboard (taken vs predicted, hit rate, drift).

### Phase 4: Live execution (deferred, gated)
- Real order placement needs a venue with a Linux-usable API. cTrader Open API (KYC pending) is the target;
  a Windows MT5 bridge is the fragile fallback. Deriv here is market data only (options venue, no CFD fills).
- Live stays off until: Phase 2 shows positive out-of-sample expectancy, paper evidence over weeks agrees,
  and a human approval gate plus kill switch and reconciliation are in place. Same NO-GO discipline as docs/GO_NO_GO.md.

## Ground rules

- The analyser keeps running (live alerts + paper evidence) during the whole rebuild.
- No profitability promises. Every claim backed by a real backtest or paper report, with the sample size shown.
- Deterministic engines only. AI explains, never invents data or bypasses risk.
