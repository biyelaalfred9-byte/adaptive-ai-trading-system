from datetime import datetime, timedelta, timezone

import pytest

from trading_system.domain import ExecutionResult, OrderRequest, Side
from trading_system.journal import TradeJournal


def record(journal, order_id, entry_time):
    order = OrderRequest("BTC/USDT", Side.BUY, 0.1, 100.0)
    fill = ExecutionResult(order_id, "filled", 0.1, 100.0, simulated=True)
    journal.record(order, fill, entry_time=entry_time)


def test_journal_reports_frequency_from_paper_entry_timestamps(tmp_path):
    journal = TradeJournal(tmp_path / "journal.db")
    start = datetime(2026, 11, 1, tzinfo=timezone.utc)
    record(journal, "one", start)
    record(journal, "two", start + timedelta(minutes=30))
    record(journal, "three", start + timedelta(days=1))

    report = journal.frequency_report()

    assert report.trade_count == 3
    assert report.active_days == 2
    assert report.average_trades_per_active_day == 1.5
    assert report.maximum_trades_in_one_day == 2
    assert report.median_minutes_between_entries == 720


def test_journal_frequency_is_empty_before_any_paper_fills(tmp_path):
    report = TradeJournal(tmp_path / "empty.db").frequency_report()

    assert report.trade_count == 0
    assert report.active_days == 0
    assert report.median_minutes_between_entries is None


def test_journal_rejects_naive_entry_timestamp(tmp_path):
    journal = TradeJournal(tmp_path / "journal.db")
    order = OrderRequest("BTC/USDT", Side.BUY, 0.1, 100.0)
    fill = ExecutionResult("naive", "filled", 0.1, 100.0, simulated=True)

    with pytest.raises(ValueError, match="timezone-aware"):
        journal.record(order, fill, entry_time=datetime(2026, 11, 1))
