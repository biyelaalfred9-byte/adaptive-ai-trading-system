"""Chronological walk-forward splits and conservative fold qualification helpers."""
from __future__ import annotations
from dataclasses import dataclass
from math import isfinite
from typing import Sequence

@dataclass(frozen=True)
class WalkForwardSplit:
    train_start: int
    train_end: int
    test_start: int
    test_end: int

@dataclass(frozen=True)
class FoldMetrics:
    trade_count: int
    profit_factor: float
    net_return: float
    max_drawdown: float

@dataclass(frozen=True)
class ValidationDecision:
    qualified: bool
    profitable_fold_fraction: float
    total_test_trades: int
    reasons: tuple[str, ...]

def rolling_walk_forward_splits(data_length: int, *, train_size: int, test_size: int,
                                step_size: int | None = None) -> tuple[WalkForwardSplit, ...]:
    if data_length < 1 or train_size < 2 or test_size < 1:
        raise ValueError("data_length, train_size and test_size must be positive; train_size >= 2")
    step = test_size if step_size is None else step_size
    if step < 1:
        raise ValueError("step_size must be positive")
    result = []
    start = 0
    while start + train_size + test_size <= data_length:
        train_end = start + train_size
        test_end = train_end + test_size
        result.append(WalkForwardSplit(start, train_end, train_end, test_end))
        start += step
    return tuple(result)

def qualify_walk_forward(folds: Sequence[FoldMetrics], *, min_trades: int = 30,
                         min_profitable_fraction: float = 0.60, min_profit_factor: float = 1.10,
                         max_drawdown: float = 0.05) -> ValidationDecision:
    if not folds or min_trades < 1 or not 0 < min_profitable_fraction <= 1 or min_profit_factor <= 0 or not 0 < max_drawdown < 1:
        raise ValueError("invalid folds or qualification thresholds")
    reasons = []
    for f in folds:
        if f.trade_count < 0 or not isfinite(f.profit_factor) or f.profit_factor < 0 or not isfinite(f.net_return) or not isfinite(f.max_drawdown) or not 0 <= f.max_drawdown <= 1:
            raise ValueError("fold metrics must be finite and within valid ranges")
    total = sum(f.trade_count for f in folds)
    profitable = sum(f.net_return > 0 for f in folds) / len(folds)
    # PF is weighted by aggregate gross P/L only if callers provide that data.
    # Here use the conservative minimum fold PF, not an average that hides weak folds.
    worst_pf = min(f.profit_factor for f in folds)
    worst_dd = max(f.max_drawdown for f in folds)
    if total < min_trades: reasons.append(f"only {total} test trades; need {min_trades}")
    if profitable < min_profitable_fraction: reasons.append("too few profitable test folds")
    if worst_pf < min_profit_factor: reasons.append("at least one fold below minimum profit factor")
    if worst_dd > max_drawdown: reasons.append("at least one fold exceeds maximum drawdown")
    return ValidationDecision(not reasons, profitable, total, tuple(reasons))
