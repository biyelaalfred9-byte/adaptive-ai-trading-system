"""Research-only wrapper for measuring regime-filter impact.

The wrapped strategy only sees candles supplied by the chronological backtester.
Regime classification and filtering therefore use completed candles available at
signal time. This wrapper has no execution, portfolio, or risk-gate access.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from trading_system.domain import Signal
from trading_system.market_data.models import Candle
from trading_system.market_regime import classify_market_regime
from trading_system.signal_filter import RegimeAwareSignalFilter, SignalFilterConfig


@dataclass
class RegimeFilteredStrategy:
    """Apply a descriptive regime filter to one existing signal generator."""

    strategy: object
    lookback: int = 48
    periods_per_year: int = 365 * 24
    signal_filter: RegimeAwareSignalFilter | None = None

    def __post_init__(self) -> None:
        if self.lookback < 3 or self.periods_per_year < 1:
            raise ValueError("lookback must be >= 3 and periods_per_year positive")
        if self.signal_filter is None:
            self.signal_filter = RegimeAwareSignalFilter(SignalFilterConfig())

    @property
    def name(self) -> str:
        return f"{self.strategy.name}_regime_filtered"

    def generate(self, candles: Sequence[Candle]) -> Signal | None:
        signal = self.strategy.generate(candles)
        if signal is None:
            return None
        closes = [candle.close for candle in candles[-self.lookback:]]
        regime = classify_market_regime(
            closes, periods_per_year=self.periods_per_year
        ).regime
        result = self.signal_filter.apply([signal], regime)
        return result.accepted[0] if result.accepted else None


def regime_comparison_strategies(strategies: Sequence[object]) -> tuple[object, ...]:
    """Return baseline and paired regime-filtered versions of each strategy."""
    names = [strategy.name for strategy in strategies]
    if not names or len(names) != len(set(names)):
        raise ValueError("strategies must be non-empty and uniquely named")
    wrapped = [RegimeFilteredStrategy(strategy) for strategy in strategies]
    return tuple(strategies) + tuple(wrapped)
