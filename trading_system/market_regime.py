"""Transparent OHLC-close regime classifier; inputs must be chronological history."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from math import isfinite, sqrt
from statistics import fmean, pstdev
from typing import Iterable

class Regime(str, Enum):
    INSUFFICIENT_DATA = "insufficient_data"
    TRENDING_UP = "trending_up"
    TRENDING_DOWN = "trending_down"
    RANGING = "ranging"
    HIGH_VOLATILITY = "high_volatility"

@dataclass(frozen=True)
class RegimeResult:
    regime: Regime
    trend_efficiency: float | None
    annualized_volatility: float | None
    observations: int

def classify_market_regime(closes: Iterable[float], *, trend_threshold: float = 0.35,
                           high_volatility_threshold: float = 1.00,
                           periods_per_year: int = 365 * 24) -> RegimeResult:
    """Classify recent close-to-close returns; volatility takes precedence.

    This is a descriptive filter, not a prediction. Use only completed candles.
    """
    prices = list(closes)
    if any(not isfinite(p) or p <= 0 for p in prices):
        raise ValueError("closes must be finite positive prices")
    if not 0 < trend_threshold <= 1 or high_volatility_threshold <= 0 or periods_per_year <= 0:
        raise ValueError("invalid regime thresholds")
    if len(prices) < 3:
        return RegimeResult(Regime.INSUFFICIENT_DATA, None, None, len(prices))
    changes = [prices[i] / prices[i-1] - 1 for i in range(1, len(prices))]
    path = sum(abs(x) for x in changes)
    efficiency = abs(sum(changes)) / path if path else 0.0
    vol = pstdev(changes) * sqrt(periods_per_year)
    if vol >= high_volatility_threshold:
        regime = Regime.HIGH_VOLATILITY
    elif efficiency >= trend_threshold:
        regime = Regime.TRENDING_UP if sum(changes) > 0 else Regime.TRENDING_DOWN
    else:
        regime = Regime.RANGING
    return RegimeResult(regime, efficiency, vol, len(prices))
