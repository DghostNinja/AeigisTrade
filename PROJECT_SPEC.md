# PROJECT: AI-POWERED MULTI-MARKET SMC TRADING SYSTEM

## 1. Your Role

Act as a senior quantitative developer, algorithmic trading engineer, financial systems architect, and application security engineer.

Your task is to design, implement, test, and document a sophisticated AI-assisted trading system that can analyze markets, identify high-probability trading opportunities, manage risk, maintain a trading journal, and eventually execute approved trades.

This system will be used with real financial capital. Treat correctness, reliability, security, risk management, and testing as critical requirements.

Do not rush implementation. Do not take shortcuts. Do not assume that working code means a profitable trading strategy.

Primary objective: Build a system that prioritizes capital preservation and only takes trades when the strategy's conditions are satisfied and validated by historical and forward-testing evidence.

Never promise profitability, guaranteed predictions, or loss-free trading.

## 2. Core Architecture

Use a modular architecture with clearly separated responsibilities.

### AI and orchestration
- Hermes: Persistent trading analyst, research assistant, strategy knowledge, monitoring, journaling, and performance reviews.
- OpenCode: Development, coding, orchestration, and MCP integration.
- Use configurable AI models to control inference costs.
- AI should interpret structured analysis and explain decisions, not independently invent market data or calculate critical risk values.

### Market connectivity
- MetaTrader 5: Forex and broker-supported crypto instruments.
- CCXT: Exchange connectivity for supported crypto spot and futures markets.
- Build separate adapters for MT5 and crypto exchanges.
- Normalize candle, ticker, position, order, and account data into consistent internal formats.
- Verify symbol specifications, contract sizes, tick values, leverage, fees, spreads, and minimum order sizes.

Important: MT5 and exchange-native crypto markets are separate integrations. Do not assume that every crypto instrument is available through an MT5 broker.

### Analysis engine
- Python
- pandas and NumPy
- Deterministic market structure and SMC calculations.
- Configurable indicators and supporting filters.
- Historical data storage and analysis.

### Storage
- SQLite as the local source of truth.
- Notion as the visual trading journal and reporting dashboard.
- Store market data references, analysis, trades, execution records, and testing results locally.
- Notion synchronization must never be required for trade execution.

### Integration
Build modular MCP servers or equivalent interfaces for:
- MT5 market data and account information.
- Crypto market data and exchange connectivity.
- SMC analysis.
- Risk management.
- Trade proposals and execution.
- Backtesting and forward testing.
- Trade journaling and performance reporting.

## 3. Trading Strategy: Smart Money Concepts

SMC is the primary trading methodology.

The main strategy is:

BOS -> Order Block identification -> Retest -> M5 confirmation -> Risk validation -> Trade proposal.

Use a multi-timeframe approach.

### H4: Directional bias
Analyze:
- Major swing highs and lows.
- External market structure.
- Confirmed bullish and bearish BOS.
- CHoCH where applicable.
- Major liquidity pools.
- Premium and discount zones.
- Significant order blocks.
- Market trend or ranging conditions.

Return one of: Bullish / Bearish / Neutral

Do not force a directional bias when market structure is unclear.

### M15: Setup identification
Look for:
- BOS aligned with H4 bias.
- Displacement supporting the break.
- The last opposing candle before the displacement that caused the BOS.
- Valid order block boundaries.
- Freshness and mitigation status.
- Relevant liquidity and fair value gaps.
- Whether the setup remains valid.

Record the exact candle timestamps and price levels used.

### M5: Entry confirmation
When price returns to the M15 order block:
- Confirm that price has actually reached the zone.
- Evaluate rejection and reaction.
- Look for supporting micro-BOS or other configurable confirmation.
- Check whether the original setup is still valid.
- Evaluate spread, volatility, and execution conditions.

A simple touch of an order block must not automatically trigger an entry.

### SMC implementation requirements
- Use closed candles to confirm structural events.
- Avoid repainting and lookahead bias.
- Make swing detection configurable.
- Make order block definitions configurable.
- Track order blocks as fresh, partially mitigated, fully mitigated, or invalidated.
- Record the BOS that created each order block.
- Account for displacement and liquidity context.
- Never silently change the strategy's definitions between backtests and live operation.

The engine must be deterministic and independently testable. AI should explain the engine's findings rather than replace its calculations.

## 4. Trade Decision Engine

Implement an explicit trade state machine:

1. BIAS_ESTABLISHED
2. BOS_CONFIRMED
3. ORDER_BLOCK_IDENTIFIED
4. WAITING_FOR_RETEST
5. RETEST_DETECTED
6. WAITING_FOR_M5_CONFIRMATION
7. RISK_VALIDATION
8. TRADE_PROPOSED
9. APPROVED or REJECTED
10. EXECUTED
11. TRADE_MONITORING
12. TRADE_CLOSED
13. TRADE_REVIEWED

Include timeout, invalidation, cancellation, and error states.

Every transition must have explicit conditions and be logged.

The system must be comfortable returning: NO TRADE

Do not manufacture opportunities to satisfy a trading frequency target.

## 5. Risk Management: Highest Priority

Develop an independent risk engine.

The risk engine must not depend on an LLM to calculate position sizes, stop losses, or exposure.

Initial configurable demo defaults:
- Risk per trade: 0.5% of account equity.
- Maximum daily loss: 2%.
- Maximum concurrent positions: 2.
- Minimum risk-to-reward: 1:2.
- Mandatory stop loss.
- No averaging down.
- No uncontrolled martingale.
- No automatic increase in position size after losses.
- No trade when market data is stale or incomplete.

These are starting parameters, not guaranteed safe limits. Make them configurable and validate them against the strategy and instrument specifications.

Implement:
- Position sizing using actual broker or exchange contract specifications.
- Stop-loss and take-profit validation.
- Spread and commission calculations.
- Slippage assumptions.
- Funding and swap costs where applicable.
- Maximum total exposure.
- Correlated-position exposure checks.
- Daily and weekly loss limits.
- Drawdown monitoring.
- Consecutive-loss protection.
- Margin and liquidation-distance checks for leveraged products.
- Trading-session filters.
- Emergency kill switch.

If any critical risk check fails, reject the trade.

Never allow an AI instruction to override risk-engine restrictions.

## 6. Backtesting: Mandatory Before Forward Testing

Build a proper historical backtesting engine before enabling live execution.

The backtester must support:
- Forex and crypto instruments.
- Multiple timeframes.
- Historical OHLCV data.
- Spread, commissions, swaps, funding, and slippage.
- Realistic entry and exit simulation.
- Stop-loss and take-profit execution.
- Partial fills where relevant.
- Position sizing and account equity simulation.
- Multiple simultaneous positions.
- Different market regimes.

### Prevent misleading results
Explicitly guard against:
- Lookahead bias.
- Data leakage.
- Repainting indicators.
- Survivorship bias where relevant.
- Unrealistic fills.
- Ignoring transaction costs.
- Overfitting.
- Incorrect candle alignment.
- Using incomplete candles as confirmed signals.

Use chronological train, validation, and out-of-sample test periods.

Include walk-forward testing and parameter sensitivity analysis.

Do not optimize parameters against the entire historical dataset and report the same dataset as proof of performance.

### Required backtest metrics
Report:
- Total trades.
- Win rate.
- Profit factor.
- Net profit and loss.
- Maximum drawdown.
- Average R multiple.
- Expectancy per trade.
- Average win and average loss.
- Consecutive wins and losses.
- Recovery factor.
- Risk-adjusted performance metrics where appropriate.
- Performance after fees and slippage.
- Results by symbol.
- Results by timeframe.
- Results by trading session.
- Results by market regime.
- Long versus short performance.

Compare the strategy against a suitable baseline.

The system must produce reproducible reports with the tested configuration, code version, data period, and dataset reference.

A profitable backtest alone is not sufficient evidence for live trading.

## 7. Forward Testing and Paper Trading

After passing historical validation, implement a forward-testing environment.

Requirements:
- Connect to live market data.
- Generate signals using the exact production analysis engine.
- Simulate orders without placing real trades.
- Record every signal, rejected setup, entry, exit, and missed opportunity.
- Apply realistic spreads, commissions, and slippage assumptions.
- Compare predicted execution with actual market conditions.
- Track performance continuously.
- Detect changes in market behaviour.

Run the system through different market conditions.

Do not allow it to move from backtesting directly to live execution.

Define minimum forward-testing requirements based on trade count, duration, market coverage, and statistical confidence. Do not treat a small sample of winning trades as proof of reliability.

If forward results materially differ from backtest expectations, investigate and resolve the difference before proceeding.

## 8. Live Trading: Strict Approval Workflow

Live trading must initially be disabled.

Implement three operating modes:
1. RESEARCH: Historical analysis and backtesting only.
2. PAPER: Live market data with simulated execution.
3. LIVE: Real account connectivity and execution.

Require an explicit configuration change and human authorization to enter LIVE mode.

Initially, every live trade must require human approval.

Before submitting an order, display:
- Instrument.
- Direction.
- H4 bias.
- M15 BOS reference.
- Order block boundaries.
- M5 confirmation.
- Entry price.
- Stop loss.
- Take profit.
- Position size.
- Monetary risk.
- Risk-to-reward ratio.
- Estimated costs.
- Reason for taking the trade.
- Risk checks passed.

Implement:
- Duplicate order prevention.
- Order idempotency.
- Broker-side execution verification.
- Reconciliation of local and broker positions.
- Handling of rejected, delayed, and partially filled orders.
- Network failure recovery.
- Safe shutdown and restart.
- Emergency trading halt.

Never assume an order succeeded because an API request returned without an obvious error.

Never store exchange withdrawal permissions in trading API keys. Use minimum required permissions and IP restrictions where supported.

Never expose API keys or credentials in prompts, logs, source code, screenshots, or reports.

## 9. Hermes Skills

Create dedicated skills with clear responsibilities.

- smc-market-structure: Analyze swings, BOS, CHoCH, trend, range, and market structure.
- smc-order-blocks: Identify order blocks, their originating BOS, boundaries, displacement, mitigation, and invalidation.
- smc-mtf-analysis: Coordinate H4, M15, and M5 analysis and identify timeframe conflicts.
- smc-entry-execution: Evaluate retests, M5 confirmation, and trade proposals.
- trading-risk-manager: Explain and enforce risk limits using the independent deterministic risk engine.
- trading-backtesting: Run backtests, interpret metrics, and compare strategy versions.
- trading-forward-testing: Monitor paper trades and compare forward performance with historical expectations.
- trading-journal: Record analysis, decisions, trades, screenshots, outcomes, and lessons.
- trading-performance-review: Analyze performance, identify recurring mistakes, and propose improvements backed by evidence.

Hermes must not automatically modify production strategy rules based on recent wins or losses.

Strategy changes must be proposed, versioned, backtested, forward-tested, and approved before deployment.

## 10. Trading Journal and Notion

Create a structured SQLite journal and synchronize useful information to Notion.

Store:
- Date and time.
- Instrument.
- Market type.
- H4 directional bias.
- M15 BOS details.
- Order block high and low.
- Order block status.
- M5 confirmation.
- Entry, stop loss, and take profit.
- Position size.
- Risk percentage.
- Risk-to-reward ratio.
- Execution costs.
- Trade outcome.
- R multiple.
- Screenshots and chart references.
- Reason for entry or rejection.
- Strategy version.
- Backtest or forward-test classification.

Create weekly and monthly performance reports.

Track:
- Setup quality.
- Win rate by setup type.
- Performance by market and timeframe.
- Performance by session.
- Average R.
- Drawdown.
- False BOS events.
- Order block retest success.
- Rejected setups.
- Strategy degradation.

SQLite remains the source of truth. Notion is a reporting and visualization layer.

If Notion is unavailable, trading and journaling must continue locally.

## 11. Monitoring and Alerts

Implement notifications for:
- New valid setups.
- Trade proposals requiring approval.
- Rejected trades and reasons.
- Executed orders.
- Stop-loss and take-profit events.
- Daily loss limit reached.
- Excessive drawdown.
- Stale market data.
- Broker or exchange disconnection.
- Unexpected positions.
- System errors.

Include a daily market summary and weekly strategy performance report.

Notifications must not be mistaken for execution confirmation.

## 12. Testing and Quality Assurance

Testing is a core deliverable, not an optional final step.

Create:
- Unit tests for every SMC calculation.
- Unit tests for position sizing and risk calculations.
- Integration tests for MT5 and exchange adapters.
- Tests for malformed and missing market data.
- Tests for candle timestamp alignment.
- Tests for order rejection and partial fills.
- Tests for network interruptions.
- Tests for duplicate order prevention.
- Tests for daily loss limits.
- Tests for restart and recovery.
- Backtest regression tests.
- Paper-trading end-to-end tests.
- Security tests for credential handling and authorization boundaries.

Use realistic historical datasets and edge cases.

Verify that identical input data and configuration produce identical deterministic analysis results.

Include test coverage reports and document any untested areas.

Do not claim a component is tested unless the relevant tests have actually run and passed.

## 13. Development Process

Work in phases. Do not attempt to build everything in one uncontrolled implementation.

**Phase 1: Discovery and architecture**
- Inspect the existing project and installed tools.
- Review current OpenCode, Hermes, MCP, MT5, CCXT, and Notion integration documentation.
- Identify platform constraints, particularly MT5 connectivity on Linux.
- Produce an architecture document.
- Define data contracts and module boundaries.

**Phase 2: Market data infrastructure**
- Implement MT5 and crypto adapters.
- Normalize data.
- Implement historical data storage.
- Add data validation and freshness checks.
- Test connectivity and recovery.

**Phase 3: Deterministic SMC engine**
- Implement H4 market bias.
- Implement M15 BOS detection.
- Implement order block identification.
- Implement M5 confirmation.
- Build visual chart annotations.
- Test every calculation against known examples.

**Phase 4: Risk engine**
- Implement independent risk calculations.
- Add account and exposure limits.
- Add stop-loss and take-profit validation.
- Test all rejection and failure scenarios.

**Phase 5: Backtesting**
- Build the simulation engine.
- Run historical tests.
- Run walk-forward and out-of-sample validation.
- Generate reports.
- Document weaknesses and failure cases.

**Phase 6: Hermes and OpenCode integration**
- Build MCP interfaces.
- Create Hermes skills.
- Connect the analysis, risk, journal, and testing tools.
- Ensure AI cannot bypass deterministic restrictions.

**Phase 7: Forward testing**
- Connect live data.
- Run paper trading.
- Collect sufficient evidence.
- Compare live simulated results against historical expectations.
- Fix discrepancies and retest.

**Phase 8: Live-readiness review**
- Perform a security review.
- Verify recovery mechanisms.
- Verify risk limits.
- Review historical and forward-testing evidence.
- Produce a clear go/no-go assessment.

**Phase 9: Controlled live deployment**
Only proceed after explicit human authorization.
Start with the smallest practical position sizes.
Keep human approval enabled.
Monitor execution and risk continuously.

## 14. Non-Negotiable Rules

1. Capital preservation comes before trade frequency.
2. Never fabricate market data or technical signals.
3. Never force a trade when conditions are unclear.
4. Never use unconfirmed candles to establish confirmed BOS.
5. Never bypass the independent risk engine.
6. Never enable live execution by default.
7. Never claim profitability based solely on backtesting.
8. Never modify a validated strategy automatically.
9. Never conceal losses, rejected signals, or system errors.
10. Every trade must be traceable to the market data, strategy version, and decision that produced it.
11. Every critical calculation must be deterministic and testable.
12. When data is unavailable, inconsistent, or stale, fail safely.
13. No live trade without a valid stop loss and successful risk validation.
14. Preserve an auditable record of all decisions and executions.

## 15. Final Deliverables

Produce:
- Complete modular source code.
- Architecture and setup documentation.
- Environment configuration example.
- Secure credential setup instructions.
- MT5 and crypto connectivity documentation.
- MCP server implementations.
- Hermes skills.
- Deterministic SMC engine.
- Independent risk engine.
- Backtesting engine.
- Forward-testing and paper-trading engine.
- SQLite database schema.
- Notion integration.
- Annotated chart visualizations.
- Automated test suite.
- Test and coverage reports.
- Historical backtest reports.
- Forward-testing reports.
- Security review.
- Live-readiness checklist.

## Final Instruction

Start by inspecting the existing environment and producing the architecture and implementation plan.

Do not immediately start generating large amounts of code.

Identify dependencies, platform limitations, integration risks, and testing requirements first.

Implement one phase at a time. Run tests before moving to the next phase. Maintain a clear record of completed work, failed tests, outstanding issues, and decisions.

If a technical assumption is uncertain, investigate it rather than guessing.

The finished system must be evidence-driven, auditable, secure, deterministic where calculations matter, and conservative with capital. A reliable NO TRADE decision is better than a poorly validated trade.
