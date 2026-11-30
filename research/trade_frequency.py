"""Trade-frequency diagnostics for research reports; no trade selection or execution."""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median
from typing import Sequence


@dataclass(frozen=True)
class TradeFrequencyReport:
    trade_count: int
    active_days: int
    average_trades_per_active_day: float
    maximum_trades_in_one_day: int
    median_minutes_between_entries: float | None


def summarize_trade_frequency(trades: Sequence[object]) -> TradeFrequencyReport:
    """Summarize entry frequency using each trade's timezone-aware entry_time.

    The function intentionally does not claim that reducing trade count improves
    returns. It is a descriptive input for later, properly re-run cooldown tests.
    """
    entries = []
    daily_counts: dict[object, int] = {}
    for trade in trades:
        entry_time = getattr(trade, "entry_time", None)
        if entry_time is None or not hasattr(entry_time, "date"):
            raise ValueError("every trade must have an entry_time")
        if entry_time.tzinfo is None or entry_time.utcoffset() is None:
            raise ValueError("entry_time values must be timezone-aware")
        entries.append(entry_time)
        day = entry_time.date()
        daily_counts[day] = daily_counts.get(day, 0) + 1

    entries.sort()
    intervals = [
        (later - earlier).total_seconds() / 60
        for earlier, later in zip(entries, entries[1:])
    ]
    count = len(entries)
    active_days = len(daily_counts)
    return TradeFrequencyReport(
        trade_count=count,
        active_days=active_days,
        average_trades_per_active_day=count / active_days if active_days else 0.0,
        maximum_trades_in_one_day=max(daily_counts.values(), default=0),
        median_minutes_between_entries=median(intervals) if intervals else None,
    )
