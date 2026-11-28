"""Strict OHLCV validation for candle feeds; no data is silently repaired."""
from __future__ import annotations
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import isfinite
from typing import Iterable

@dataclass(frozen=True)
class Candle:
    timestamp: datetime
    open: float
    high: float
    low: float
    close: float
    volume: float

@dataclass(frozen=True)
class DataIssue:
    code: str
    message: str
    timestamp: datetime | None = None

@dataclass(frozen=True)
class DataQualityReport:
    valid: bool
    candle_count: int
    issues: tuple[DataIssue, ...]

def validate_candles(candles: Iterable[Candle], *, expected_interval: timedelta | None = None,
                     max_gap_intervals: int = 1) -> DataQualityReport:
    rows = list(candles)
    issues: list[DataIssue] = []
    if expected_interval is not None and expected_interval.total_seconds() <= 0:
        raise ValueError("expected_interval must be positive")
    if max_gap_intervals < 1:
        raise ValueError("max_gap_intervals must be at least one")
    previous = None
    for i, c in enumerate(rows):
        if c.timestamp.tzinfo is None:
            issues.append(DataIssue("naive_timestamp", "timestamp must be timezone-aware", c.timestamp))
        vals = (c.open, c.high, c.low, c.close, c.volume)
        if any(not isfinite(v) for v in vals):
            issues.append(DataIssue("non_finite", "OHLCV values must be finite", c.timestamp))
            previous = c
            continue
        if min(c.open, c.high, c.low, c.close) <= 0 or c.volume < 0:
            issues.append(DataIssue("invalid_value", "prices must be positive and volume non-negative", c.timestamp))
        if c.high < max(c.open, c.close, c.low) or c.low > min(c.open, c.close, c.high):
            issues.append(DataIssue("invalid_ohlc", "high/low do not contain open and close", c.timestamp))
        if previous is not None:
            if c.timestamp <= previous.timestamp:
                code = "duplicate_timestamp" if c.timestamp == previous.timestamp else "out_of_order"
                issues.append(DataIssue(code, "timestamps must be strictly increasing", c.timestamp))
            elif expected_interval is not None:
                gap = c.timestamp - previous.timestamp
                if gap > expected_interval * max_gap_intervals:
                    issues.append(DataIssue("missing_candles", f"gap of {gap} exceeds allowed interval", c.timestamp))
        previous = c
    return DataQualityReport(not issues, len(rows), tuple(issues))
