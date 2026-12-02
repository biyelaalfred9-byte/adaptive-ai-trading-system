# Reusable component extraction register

All components are independent implementations. Status below reflects the paper-only integration as of 2026-11-30. No component is connected to a live execution path.

## 1. Trailing-stop and break-even state machine

- Reference: [Jesse](https://github.com/jesse-ai/jesse), MIT.
- Deterministic long/short stop transitions, break-even activation, favorable-extreme tracking and monotonic stop tightening.
- Stop updates use completed candles and apply to the next candle to avoid look-ahead bias.
- **Integrated:** paper portfolio and engine; updates after candle exit checks.

## 2. Execution slippage guard

- Reference: [Hummingbot](https://github.com/hummingbot/hummingbot), Apache-2.0.
- Depth-weighted VWAP estimator with insufficient-depth and maximum-adverse-slippage rejection.
- Requires synchronized order-book snapshots; **not integrated** because the current paper feed exposes candles only and no synchronized order-book source. Existing paper execution uses fixed, configured slippage assumptions instead.

## 3. Risk-budgeted position sizing

- Reference: [Jesse position-risk guidance](https://github.com/jesse-ai/jesse/blob/570e983de5fb303b88793f1d1ad25e218ed19dea/jesse/mcp/resources/position_risk.md), MIT.
- Independent risk-budget sizing includes stop distance, estimated round-trip fees and optional spot-capital cap. No leverage model.
- **Integrated:** paper coordinator; retains the 0.5% default risk and 1x capital ceiling.

## 4. Stop-loss cooldown and drawdown protection

- Reference concepts: [Freqtrade protections](https://github.com/freqtrade/freqtrade), GPL-3.0 project.
- Independent rolling stop-loss cooldown and peak-to-trough drawdown gate; no Freqtrade source copied.

## 5. Correlation-aware portfolio exposure

- Reference: portfolio-construction/risk-model concepts from [QuantConnect LEAN](https://github.com/QuantConnect/Lean), Apache-2.0.
- Adds absolute notionals of positions whose supplied historical correlation exceeds a threshold; caller must calculate correlations using past-only data.
- **Integrated:** paper coordinator enforces a 1x gross-exposure ceiling. Until historical correlations are supplied, unknown pairs are conservatively treated as correlated. This is not yet a measured correlation model.

## 6. Market-data quality validation

- Reference: data-feed validation concepts from [NautilusTrader](https://github.com/nautechsystems/nautilus_trader), LGPL-3.0.
- Flags non-finite/invalid OHLCV, naive timestamps, duplicates, out-of-order candles and excessive gaps. It never silently repairs data.
- **Integrated:** market-data service validates provider candles before returning them to storage/strategy code.

## 7. Order/fill lifecycle manager

- Reference: execution lifecycle concepts from [NautilusTrader](https://github.com/nautechsystems/nautilus_trader), LGPL-3.0.
- Tracks pending, partial, filled, cancelled and rejected states, weighted average fill price and fees; rejects overfills and terminal-state changes.
- Simulated state machine only; no exchange connectivity.
- **Integrated:** paper coordinator confirms simulated fills through the lifecycle state machine before recording positions.

## 8. Market-regime classifier

- Reference: quantitative regime-filter concepts studied in [QuantConnect LEAN](https://github.com/QuantConnect/Lean), Apache-2.0.
- Transparent close-to-close trend-efficiency and realized-volatility classifier; volatility regime takes precedence. Descriptive, not predictive.

## 9. Walk-forward validation helpers

- Reference concepts: chronological walk-forward validation and combinatorial validation research.
- Creates chronological train/test windows and applies conservative fold-level gates. Uses worst-fold PF and drawdown rather than averages that can hide failure.
- It is a validation utility, not evidence of strategy profitability. Data splits must be selected before looking at test results.
- **Research-only:** not part of live or paper order execution; use it to qualify candidates before promoting them to paper testing.

## License and isolation notes

| Project | License | Treatment |
|---|---|---|
| QuantConnect LEAN | Apache-2.0 | Architecture/design reference; no code copied |
| NautilusTrader | LGPL-3.0 | Architecture/design reference; no code copied |
| Jesse | MIT | Risk-management design reference; no code copied |
| Hummingbot | Apache-2.0 | Execution/slippage design reference; no code copied |
| Freqtrade | GPL-3.0 | Protection concepts only; no source copied into core |

NostalgiaForInfinity V5 remains isolated due to GPL-3.0 lineage and unverified independent performance. Do not merge its strategy source into the core without a licensing decision and reproducible evidence.

Paper/research only. Existing live-trading disablement remains unchanged. These modules have no credentials, broker adapters or live-order path.


## 10. Regime-filter comparison harness

- Added `trading_system.research_regime.RegimeFilteredStrategy` as a research-only wrapper.
- Each baseline strategy can be paired with a filtered copy. Both are evaluated on the same chronological folds, candle data, and configured transaction costs by the existing research runner.
- The wrapper classifies only the latest completed candles available when a signal is generated. It does not read future candles or connect to the paper execution path.
- Default behavior blocks high-volatility and insufficient-data regimes, rejects counter-trend signals, and permits only mean-reversion signals in ranges.
- This is an experiment, not an assumed improvement. Compare trade count, after-cost PnL, profit factor, profitable-fold ratio, and worst-fold drawdown. A filter that merely reduces trades or worsens net results must not be promoted.
- Baseline strategies remain in the comparison unchanged. Live trading remains disabled.
