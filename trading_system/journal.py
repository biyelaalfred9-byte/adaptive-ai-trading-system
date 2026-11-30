import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from .domain import ExecutionResult, OrderRequest
from .trade_frequency import summarize_trade_frequency


class TradeJournal:
    def __init__(self, path: str = "trading_journal.sqlite3"):
        self.path = str(Path(path))
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS paper_trades (
                    order_id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    side TEXT NOT NULL,
                    quantity REAL NOT NULL,
                    reference_price REAL NOT NULL,
                    filled_quantity REAL NOT NULL,
                    average_price REAL NOT NULL,
                    status TEXT NOT NULL,
                    simulated INTEGER NOT NULL,
                    fee_paid REAL NOT NULL DEFAULT 0,
                    spread_cost REAL NOT NULL DEFAULT 0,
                    slippage_cost REAL NOT NULL DEFAULT 0
                )
            """)
            # Migrate databases created by the earlier nine-column schema.
            columns = {row[1] for row in db.execute("PRAGMA table_info(paper_trades)")}
            for name in ("fee_paid", "spread_cost", "slippage_cost"):
                if name not in columns:
                    db.execute(f"ALTER TABLE paper_trades ADD COLUMN {name} REAL NOT NULL DEFAULT 0")
            if "entry_time" not in columns:
                db.execute("ALTER TABLE paper_trades ADD COLUMN entry_time TEXT")

    def _connect(self):
        return sqlite3.connect(self.path)

    def record(self, order: OrderRequest, result: ExecutionResult,
               entry_time: datetime | None = None) -> None:
        if not result.simulated:
            raise ValueError("initial journal accepts paper fills only")
        timestamp = entry_time or datetime.now(timezone.utc)
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("entry_time must be timezone-aware")
        with self._connect() as db:
            db.execute("""
                INSERT INTO paper_trades (
                    order_id, symbol, side, quantity, reference_price,
                    filled_quantity, average_price, status, simulated,
                    fee_paid, spread_cost, slippage_cost, entry_time
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                result.order_id, order.symbol, order.side.value, order.quantity,
                order.reference_price, result.filled_quantity, result.average_price,
                result.status, 1, result.fee_paid, result.spread_cost,
                result.slippage_cost, timestamp.isoformat()
            ))

    def frequency_report(self):
        """Return entry-frequency statistics for journaled paper fills."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT entry_time FROM paper_trades "
                "WHERE simulated=1 AND entry_time IS NOT NULL ORDER BY entry_time"
            ).fetchall()
        trades = [SimpleNamespace(entry_time=datetime.fromisoformat(row[0]))
                  for row in rows]
        return summarize_trade_frequency(trades)
