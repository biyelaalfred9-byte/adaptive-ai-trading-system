"""Leakage-aware nearest-neighbour memory for completed OHLCV windows.

Features are calculated only from candles at or before an observation timestamp.
Forward outcomes are stored separately as labels and are never part of the vector.
Queries exclude examples whose outcome window had not finished by query time.
This module is research-only and has no execution or risk-gate integration.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import pstdev
from typing import Sequence

from trading_system.market_data.models import Candle


FEATURE_NAMES = (
    "return_1", "return_3", "return_6", "return_12",
    "volatility_12", "range_12", "body_range", "volume_ratio_12",
    "trend_acceleration",
)


@dataclass(frozen=True)
class PatternMatch:
    market: str
    symbol: str
    timeframe: str
    observed_at: datetime
    label_available_at: datetime
    similarity: float
    forward_return_pct: float
    max_adverse_pct: float
    max_favorable_pct: float


@dataclass(frozen=True)
class PatternSummary:
    matches: tuple[PatternMatch, ...]
    sample_count: int
    positive_return_rate: float | None
    average_forward_return_pct: float | None
    average_max_adverse_pct: float | None
    average_max_favorable_pct: float | None


def _candle_duration(timeframe: str) -> timedelta:
    value = timeframe.upper()
    aliases = {"D": "1D", "W": "1W"}
    value = aliases.get(value, value)
    if timeframe in {"M", "1M"}:
        return timedelta(days=30)
    match = re.fullmatch(r"([SMHDW])(\d+)", value)
    if match:
        value = match.group(2) + match.group(1)
    match = re.fullmatch(r"(\d+)([SMHDW])", value)
    if not match:
        raise ValueError(f"unsupported candle timeframe: {timeframe}")
    amount, unit = int(match.group(1)), match.group(2)
    return {
        "S": timedelta(seconds=amount), "M": timedelta(minutes=amount),
        "H": timedelta(hours=amount), "D": timedelta(days=amount),
        "W": timedelta(weeks=amount),
    }[unit]


def _log_return(a: float, b: float) -> float:
    return math.log(b / a)


def extract_features(candles: Sequence[Candle]) -> tuple[float, ...]:
    """Extract bounded, scale-independent features from the latest 24+ closed bars."""
    if len(candles) < 24:
        raise ValueError("at least 24 completed candles are required")
    closes = [float(c.close) for c in candles]
    last = candles[-1]
    returns = [_log_return(closes[i - 1], closes[i]) for i in range(1, len(closes))]
    r1, r3, r6, r12 = (
        _log_return(closes[-2], closes[-1]),
        _log_return(closes[-4], closes[-1]),
        _log_return(closes[-7], closes[-1]),
        _log_return(closes[-13], closes[-1]),
    )
    recent_returns = returns[-12:]
    volatility = pstdev(recent_returns) if len(recent_returns) > 1 else 0.0
    recent_range = sum((c.high - c.low) / c.close for c in candles[-12:]) / 12
    candle_range = max(last.high - last.low, 1e-12)
    body_range = (last.close - last.open) / candle_range
    prior_volumes = [c.volume for c in candles[-13:-1]]
    mean_volume = sum(prior_volumes) / len(prior_volumes)
    volume_ratio = (last.volume / mean_volume - 1.0) if mean_volume > 0 else 0.0
    acceleration = r6 - (r12 / 2.0)
    values = (r1 * 100.0, r3 * 100.0, r6 * 100.0, r12 * 100.0,
              volatility * 100.0, recent_range * 100.0, body_range,
              math.tanh(volume_ratio), acceleration * 100.0)
    if not all(math.isfinite(v) for v in values):
        raise ValueError("feature vector contains a non-finite value")
    return tuple(float(v) for v in values)


class PatternMemory:
    """SQLite-backed cosine-neighbour index with strictly chronological labels."""

    def __init__(self, path: str | Path = "pattern_memory.sqlite3"):
        self.path = str(path)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS pattern_examples (
                    market TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    timeframe TEXT NOT NULL,
                    observed_at TEXT NOT NULL,
                    label_available_at TEXT NOT NULL,
                    features TEXT NOT NULL,
                    forward_return_pct REAL NOT NULL,
                    max_adverse_pct REAL NOT NULL,
                    max_favorable_pct REAL NOT NULL,
                    PRIMARY KEY (market, symbol, timeframe, observed_at)
                )
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_pattern_query
                ON pattern_examples(market, symbol, timeframe, label_available_at)
            """)

    def _connect(self):
        return sqlite3.connect(self.path)

    @staticmethod
    def _outcome(future: Sequence[Candle], reference_close: float) -> tuple[float, float, float]:
        if not future:
            raise ValueError("future outcome window cannot be empty")
        returns = [
            (c.close / reference_close - 1.0) * 100.0 for c in future
        ]
        excursions = [
            ((c.low / reference_close) - 1.0) * 100.0 for c in future
        ] + [
            ((c.high / reference_close) - 1.0) * 100.0 for c in future
        ]
        return returns[-1], min(excursions), max(excursions)

    def build(self, candles: Sequence[Candle], *, horizon: int = 6,
              lookback: int = 24) -> int:
        """Index examples whose complete forward label is present in the supplied series."""
        if horizon < 1 or lookback < 24:
            raise ValueError("horizon must be positive and lookback must be at least 24")
        ordered = sorted(candles, key=lambda c: c.timestamp)
        if not ordered:
            return 0
        identity = {(c.market, c.symbol, c.timeframe) for c in ordered}
        if len(identity) != 1:
            raise ValueError("build accepts exactly one market/symbol/timeframe series")
        rows = []
        for end in range(lookback - 1, len(ordered) - horizon):
            window = ordered[end - lookback + 1:end + 1]
            future = ordered[end + 1:end + 1 + horizon]
            features = extract_features(window)
            final = future[-1]
            forward, adverse, favorable = self._outcome(future, window[-1].close)
            rows.append((
                ordered[end].market, ordered[end].symbol, ordered[end].timeframe,
                (ordered[end].timestamp + _candle_duration(ordered[end].timeframe)).astimezone(timezone.utc).isoformat(),
                (final.timestamp + _candle_duration(final.timeframe)).astimezone(timezone.utc).isoformat(),
                json.dumps(features, separators=(",", ":")),
                forward, adverse, favorable,
            ))
        with self._connect() as db:
            db.executemany("""
                INSERT INTO pattern_examples VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(market, symbol, timeframe, observed_at) DO UPDATE SET
                    label_available_at=excluded.label_available_at,
                    features=excluded.features,
                    forward_return_pct=excluded.forward_return_pct,
                    max_adverse_pct=excluded.max_adverse_pct,
                    max_favorable_pct=excluded.max_favorable_pct
            """, rows)
        return len(rows)

    def query(self, candles: Sequence[Candle], *, top_k: int = 20,
              min_similarity: float = 0.80) -> PatternSummary:
        """Find similar examples only after their entire outcome window was observable."""
        if top_k < 1 or not 0 <= min_similarity <= 1:
            raise ValueError("top_k must be positive and min_similarity between 0 and 1")
        if not candles:
            raise ValueError("query requires completed candles")
        query_candle = candles[-1]
        query_time = (query_candle.timestamp + _candle_duration(query_candle.timeframe)).astimezone(timezone.utc)
        vector = extract_features(candles)
        with self._connect() as db:
            rows = db.execute("""
                SELECT observed_at, label_available_at, features,
                       forward_return_pct, max_adverse_pct, max_favorable_pct
                FROM pattern_examples
                WHERE market=? AND symbol=? AND timeframe=?
                  AND label_available_at <= ?
                  AND observed_at < ?
                ORDER BY observed_at DESC
            """, (
                query_candle.market, query_candle.symbol, query_candle.timeframe,
                query_time.isoformat(), query_time.isoformat(),
            )).fetchall()
        scored = []
        qnorm = math.sqrt(sum(x * x for x in vector))
        for observed, available, raw_features, forward, adverse, favorable in rows:
            candidate = json.loads(raw_features)
            norm = math.sqrt(sum(x * x for x in candidate))
            similarity = (
                sum(a * b for a, b in zip(vector, candidate)) / (qnorm * norm)
                if qnorm and norm else 0.0
            )
            if similarity >= min_similarity:
                scored.append(PatternMatch(
                    query_candle.market, query_candle.symbol, query_candle.timeframe,
                    datetime.fromisoformat(observed), datetime.fromisoformat(available),
                    similarity, float(forward), float(adverse), float(favorable),
                ))
        scored.sort(key=lambda item: (-item.similarity, item.observed_at))
        matches = tuple(scored[:top_k])
        count = len(matches)
        mean = lambda values: sum(values) / len(values) if values else None
        return PatternSummary(
            matches=matches,
            sample_count=count,
            positive_return_rate=(
                sum(item.forward_return_pct > 0 for item in matches) / count
                if count else None
            ),
            average_forward_return_pct=mean([m.forward_return_pct for m in matches]),
            average_max_adverse_pct=mean([m.max_adverse_pct for m in matches]),
            average_max_favorable_pct=mean([m.max_favorable_pct for m in matches]),
        )
