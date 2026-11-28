# Reusable component extraction register

All components below are independent implementations and remain standalone. None is wired into the paper engine or a live execution path.

## 1. Trailing-stop and break-even state machine

- Reference: [Jesse](https://github.com/jesse-ai/jesse), MIT.
- Deterministic long/short stop transitions, break-even activation, favorable-extreme tracking and monotonic stop tightening.
- Stop updates use completed candles and apply to the next candle to avoid look-ahead bias.

## 2. Execution slippage guard

- Reference: [Hummingbot](https://github.com/hummingbot/hummingbot), Apache-2.0.
- Depth-weighted VWAP estimator with insufficient-depth and maximum-adverse-slippage rejection.
- Requires synchronized order-book snapshots; not connected to candle-only feed.

## 3. Risk-budgeted position sizing

- Reference: [Jesse position-risk guidance](https://github.com/jesse-ai/jesse/blob/570e983de5fb303b88793f1d1ad25e218ed19dea/jesse/mcp/resources/position_risk.md), MIT.
- Independent risk-budget sizing includes stop distance, estimated round-trip fees and optional spot-capital cap. No leverage model.

## 4. Stop-loss cooldown and drawdown protection

- Reference concepts: [Freqtrade protections](https://github.com/freqtrade/freqtrade), GPL-3.0 project.
- Independent rolling stop-loss cooldown and peak-to-trough drawdown gate; no Freqtrade source copied.

## 5. Correlation-aware portfolio exposure

- Reference: portfolio-construction/risk-model concepts from [QuantConnect LEAN](https://github.com/QuantConnect/Lean), Apache-2.0.
- Adds absolute notionals of positions whose supplied historical correlation exceeds a threshold; missing correlations default to zero. Caller must calculate correlations using past-only data.
- Standalone; does not infer correlation or place orders.

## 6. Market-data quality validation

- Reference: data-feed validation concepts from [NautilusTrader](https://github.com/nautechsystems/nautilus_trader), LGPL-3.0.
- Flags non-finite/invalid OHLCV, naive timestamps, duplicates, out-of-order candles and excessive gaps. It never silently repairs data.

## 7. Order/fill lifecycle manager

- Reference: execution lifecycle concepts from [NautilusTrader](https://github.com/nautechsystems/nautilus_trader), LGPL-3.0.
- Tracks pending, partial, filled, cancelled and rejected states, weighted average fill price and fees; rejects overfills and terminal-state changes.
- Simulated state machine only; no exchange connectivity.

## 8. Market-regime classifier

- Reference: quantitative regime-filter concepts studied in [QuantConnect LEAN](https://github.com/QuantConnect/Lean), Apache-2.0.
- Transparent close-to-close trend-efficiency and realized-volatility classifier; volatility regime takes precedence. Descriptive, not predictive.

## 9. Walk-forward validation helpers

- Reference concepts: chronological walk-forward validation and combinatorial validation research.
- Creates chronological train/test windows and applies conservative fold-level gates. Uses worst-fold PF and drawdown rather than averages that can hide failure.
- It is a validation utility, not evidence of strategy profitability. Data splits must be selected before looking at test results.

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
