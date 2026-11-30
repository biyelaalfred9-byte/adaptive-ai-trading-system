from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from trading_system.trade_frequency import summarize_trade_frequency


def trade_at(value):
    return SimpleNamespace(entry_time=value)


def test_frequency_report_counts_active_days_and_entry_spacing():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    report = summarize_trade_frequency([
        trade_at(start),
        trade_at(start + timedelta(minutes=30)),
        trade_at(start + timedelta(days=1)),
    ])
    assert report.trade_count == 3
    assert report.active_days == 2
    assert report.average_trades_per_active_day == 1.5
    assert report.maximum_trades_in_one_day == 2
    assert report.median_minutes_between_entries == 720


def test_empty_frequency_report_is_safe():
    report = summarize_trade_frequency([])
    assert report.trade_count == 0
    assert report.active_days == 0
    assert report.median_minutes_between_entries is None


def test_naive_entry_times_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        summarize_trade_frequency([
            trade_at(datetime(2026, 1, 1))
        ])
