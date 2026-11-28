"""Correlation-aware portfolio exposure guard (standalone, paper/research only)."""
from __future__ import annotations
from dataclasses import dataclass
from math import isfinite
from typing import Mapping

@dataclass(frozen=True)
class ExposurePosition:
    symbol: str
    signed_notional: float

@dataclass(frozen=True)
class ExposureDecision:
    accepted: bool
    correlated_notional: float
    projected_fraction: float
    reason: str

class PortfolioExposureGuard:
    """Caps notional concentrated in assets correlated above a chosen threshold.

    Correlations must be estimated from past data only and supplied by caller.
    Missing correlations are treated as uncorrelated (0), never guessed.
    """
    def __init__(self, max_fraction: float = 0.30, correlation_threshold: float = 0.75):
        if not isfinite(max_fraction) or not 0 < max_fraction <= 1:
            raise ValueError("max_fraction must be in (0, 1]")
        if not isfinite(correlation_threshold) or not 0 < correlation_threshold <= 1:
            raise ValueError("correlation_threshold must be in (0, 1]")
        self.max_fraction = max_fraction
        self.correlation_threshold = correlation_threshold

    def evaluate(self, *, equity: float, candidate: ExposurePosition,
                 positions: list[ExposurePosition],
                 correlations: Mapping[tuple[str, str], float]) -> ExposureDecision:
        if not isfinite(equity) or equity <= 0:
            raise ValueError("equity must be positive and finite")
        if not candidate.symbol or not isfinite(candidate.signed_notional) or candidate.signed_notional == 0:
            raise ValueError("candidate requires symbol and non-zero finite notional")
        correlated = abs(candidate.signed_notional)
        for p in positions:
            if not p.symbol or not isfinite(p.signed_notional):
                raise ValueError("positions require symbols and finite notionals")
            if p.symbol == candidate.symbol:
                corr = 1.0
            else:
                corr = correlations.get((candidate.symbol, p.symbol),
                        correlations.get((p.symbol, candidate.symbol), 0.0))
            if not isfinite(corr) or not -1 <= corr <= 1:
                raise ValueError("correlations must be finite and between -1 and 1")
            if abs(corr) >= self.correlation_threshold:
                correlated += abs(p.signed_notional)
        fraction = correlated / equity
        accepted = fraction <= self.max_fraction
        return ExposureDecision(accepted, correlated, fraction,
            "within correlated exposure limit" if accepted else "correlated exposure limit exceeded")
