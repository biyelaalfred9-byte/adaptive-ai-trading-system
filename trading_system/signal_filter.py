"""Standalone regime-aware signal filtering.

This module is deliberately not wired into the paper engine yet. It lets
research compare filtered and unfiltered signals before any live integration.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from trading_system.domain import Side, Signal
from trading_system.market_regime import Regime


@dataclass(frozen=True)
class SignalFilterConfig:
    min_confidence: float = 0.70
    block_high_volatility: bool = True
    allow_ranging_mean_reversion: bool = True

    def __post_init__(self) -> None:
        if not 0 <= self.min_confidence <= 1:
            raise ValueError("min_confidence must be between 0 and 1")


@dataclass(frozen=True)
class SignalFilterResult:
    accepted: tuple[Signal, ...]
    rejected: tuple[Signal, ...]
    reasons: tuple[str, ...]


class RegimeAwareSignalFilter:
    """Keep only confidence-qualified signals aligned with the observed regime."""

    def __init__(self, config: SignalFilterConfig | None = None):
        self.config = config or SignalFilterConfig()

    def apply(self, signals: Iterable[Signal], regime: Regime) -> SignalFilterResult:
        accepted: list[Signal] = []
        rejected: list[Signal] = []
        reasons: list[str] = []
        for signal in signals:
            reason = self._rejection_reason(signal, regime)
            if reason is None:
                accepted.append(signal)
            else:
                rejected.append(signal)
                reasons.append(f"{signal.symbol}:{signal.side.value}:{reason}")
        return SignalFilterResult(tuple(accepted), tuple(rejected), tuple(reasons))

    def _rejection_reason(self, signal: Signal, regime: Regime) -> str | None:
        if signal.confidence < self.config.min_confidence:
            return "confidence_below_minimum"
        if regime in {Regime.INSUFFICIENT_DATA, Regime.HIGH_VOLATILITY}:
            if regime is Regime.HIGH_VOLATILITY and not self.config.block_high_volatility:
                return None
            return f"regime_blocked:{regime.value}"
        if regime is Regime.TRENDING_UP and signal.side is not Side.BUY:
            return "counter_trend_signal"
        if regime is Regime.TRENDING_DOWN and signal.side is not Side.SELL:
            return "counter_trend_signal"
        if regime is Regime.RANGING:
            is_mean_reversion = signal.rationale.lower().startswith("mean_reversion:")
            if not (self.config.allow_ranging_mean_reversion and is_mean_reversion):
                return "not_mean_reversion_in_range"
        return None
