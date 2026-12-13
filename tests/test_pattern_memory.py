from datetime import datetime, timedelta, timezone

import pytest

from trading_system.market_data.models import Candle
from trading_system.pattern_memory import PatternMemory, extract_features


T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def series(count=80):
    result = []
    price = 100.0
    for i in range(count):
        # Deterministic variation creates non-zero returns and ranges.
        change = (0.0015 if i % 7 < 4 else -0.0008) + ((i % 3) - 1) * 0.0002
        open_price = price
        close = price * (1 + change)
        high = max(open_price, close) * 1.002
        low = min(open_price, close) * 0.998
        result.append(Candle(
            "crypto", "BTC/USDT", "1h", T0 + timedelta(hours=i),
            open_price, high, low, close, 100 + (i % 5) * 10,
        ))
        price = close
    return result


def test_features_use_only_supplied_closed_window():
    candles = series()
    first = extract_features(candles[:24])
    second = extract_features(candles[:24] + candles[24:30])
    assert len(first) == 9
    assert first != second


def test_build_and_query_returns_only_completed_historical_labels(tmp_path):
    candles = series()
    memory = PatternMemory(tmp_path / "patterns.db")
    inserted = memory.build(candles, horizon=6, lookback=24)
    assert inserted == len(candles) - 24 - 6 + 1

    # At t=40, examples whose six-candle label ends after t=40 are excluded.
    summary = memory.query(candles[:41], top_k=100, min_similarity=0.0)
    assert summary.sample_count > 0
    assert all(match.observed_at < candles[40].timestamp for match in summary.matches)
    assert all(match.label_available_at <= candles[40].timestamp + timedelta(hours=1) for match in summary.matches)


def test_build_rejects_mixed_series(tmp_path):
    candles = series()
    other = Candle(
        "forex", "EUR_USD", "H1", candles[0].timestamp,
        1.1, 1.102, 1.098, 1.101, 100,
    )
    with pytest.raises(ValueError, match="exactly one"):
        PatternMemory(tmp_path / "patterns.db").build(candles[:30] + [other])


def test_query_requires_minimum_feature_history(tmp_path):
    with pytest.raises(ValueError, match="24"):
        extract_features(series(23))


def test_invalid_query_parameters_are_rejected(tmp_path):
    with pytest.raises(ValueError):
        PatternMemory(tmp_path / "patterns.db").query(series(), top_k=0)
