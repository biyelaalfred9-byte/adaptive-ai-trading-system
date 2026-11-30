"""Persistent paper portfolio ledger: positions, equity and risk snapshots."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from math import isfinite
from pathlib import Path
from uuid import uuid4

from .domain import ExecutionResult, OrderRequest, Side
from .risk import RiskSnapshot
from .trailing_stop import TrailingStopConfig, TrailingStopState, update_trailing_stop


@dataclass(frozen=True)
class Position:
    position_id: str
    symbol: str
    side: Side
    quantity: float
    entry_price: float
    entry_fee: float
    opened_at: datetime
    stop_loss: float | None = None
    take_profit: float | None = None


@dataclass(frozen=True)
class ExitEvent:
    position_id: str
    symbol: str
    reason: str
    exit_price: float
    exit_fee: float
    realized_pnl: float
    closed_at: datetime


@dataclass(frozen=True)
class PortfolioState:
    starting_equity: float
    realized_pnl: float
    unrealized_pnl: float
    equity: float
    daily_pnl: float
    peak_equity: float
    current_drawdown: float
    open_positions: int


class PaperPortfolio:
    """SQLite-backed ledger for simulated positions only.

    Entry/exit spread and slippage are reflected in execution average prices;
    fees are deducted separately. Funding, borrow, swap and taxes are not modeled.
    """

    def __init__(self, path: str = "paper_portfolio.sqlite3", starting_equity: float = 1000.0):
        if not isfinite(starting_equity) or starting_equity <= 0:
            raise ValueError("starting_equity must be positive and finite")
        self.path = str(Path(path))
        with self._connect() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS portfolio_meta (
                key TEXT PRIMARY KEY, value REAL NOT NULL
            )""")
            db.execute("INSERT OR IGNORE INTO portfolio_meta(key,value) VALUES('starting_equity',?)",
                       (starting_equity,))
            db.execute("INSERT OR IGNORE INTO portfolio_meta(key,value) VALUES('peak_equity',?)",
                       (starting_equity,))
            db.execute("""CREATE TABLE IF NOT EXISTS positions (
                position_id TEXT PRIMARY KEY, symbol TEXT NOT NULL, side TEXT NOT NULL,
                quantity REAL NOT NULL, entry_price REAL NOT NULL, entry_fee REAL NOT NULL,
                opened_at TEXT NOT NULL, status TEXT NOT NULL, exit_price REAL,
                exit_fee REAL, closed_at TEXT, realized_pnl REAL,
                stop_loss REAL, take_profit REAL
            )""")
            columns = {row[1] for row in db.execute("PRAGMA table_info(positions)")}
            for name in ("stop_loss", "take_profit"):
                if name not in columns:
                    db.execute(f"ALTER TABLE positions ADD COLUMN {name} REAL")
            if "exit_reason" not in columns:
                db.execute("ALTER TABLE positions ADD COLUMN exit_reason TEXT")
            db.execute("""CREATE INDEX IF NOT EXISTS idx_positions_status
                          ON positions(status, opened_at)""")
            db.execute("""CREATE TABLE IF NOT EXISTS trailing_states (
                position_id TEXT PRIMARY KEY, best_price REAL NOT NULL,
                trailing_active INTEGER NOT NULL, breakeven_active INTEGER NOT NULL
            )""")

    def _connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _utc(value: datetime | None = None) -> datetime:
        value = value or datetime.now(timezone.utc)
        if value.tzinfo is None:
            raise ValueError("timestamps must be timezone-aware")
        return value.astimezone(timezone.utc)

    def open_position(self, order: OrderRequest, execution: ExecutionResult,
                      opened_at: datetime | None = None, stop_loss: float | None = None,
                      take_profit: float | None = None) -> Position:
        if not execution.simulated:
            raise ValueError("portfolio accepts simulated fills only")
        if execution.status != "filled" or execution.filled_quantity <= 0:
            raise ValueError("a positive filled paper execution is required")
        if execution.filled_quantity > order.quantity + 1e-12:
            raise ValueError("filled quantity cannot exceed requested quantity")
        if not isfinite(execution.average_price) or execution.average_price <= 0:
            raise ValueError("execution average price must be positive and finite")
        if not isfinite(execution.fee_paid) or execution.fee_paid < 0:
            raise ValueError("execution fee must be finite and non-negative")
        if (stop_loss is None) != (take_profit is None):
            raise ValueError("stop_loss and take_profit must be supplied together")
        if stop_loss is not None:
            if not isfinite(stop_loss) or not isfinite(take_profit) or stop_loss <= 0 or take_profit <= 0:
                raise ValueError("stop-loss and take-profit must be positive and finite")
            if order.side is Side.BUY and not stop_loss < execution.average_price < take_profit:
                raise ValueError("long stop/target must bracket the actual entry fill")
            if order.side is Side.SELL and not take_profit < execution.average_price < stop_loss:
                raise ValueError("short stop/target must bracket the actual entry fill")
        timestamp = self._utc(opened_at)
        position = Position(str(uuid4()), order.symbol, order.side,
                            execution.filled_quantity, execution.average_price,
                            execution.fee_paid, timestamp, stop_loss, take_profit)
        with self._connect() as db:
            db.execute("""INSERT INTO positions
                (position_id,symbol,side,quantity,entry_price,entry_fee,opened_at,status,stop_loss,take_profit)
                VALUES(?,?,?,?,?,?,?,'open',?,?)""",
                (position.position_id, position.symbol, position.side.value,
                 position.quantity, position.entry_price, position.entry_fee,
                 timestamp.isoformat(), stop_loss, take_profit))
            if stop_loss is not None:
                db.execute("""INSERT INTO trailing_states
                    (position_id,best_price,trailing_active,breakeven_active)
                    VALUES(?,?,0,0)""", (position.position_id, execution.average_price))
        return position

    def close_position(self, position_id: str, exit_price: float,
                       exit_fee: float = 0.0,
                       closed_at: datetime | None = None,
                       exit_reason: str = "manual") -> float:
        if not isfinite(exit_price) or exit_price <= 0:
            raise ValueError("exit_price must be positive and finite")
        if not isfinite(exit_fee) or exit_fee < 0:
            raise ValueError("exit_fee must be finite and non-negative")
        timestamp = self._utc(closed_at)
        with self._connect() as db:
            row = db.execute("SELECT * FROM positions WHERE position_id=? AND status='open'",
                             (position_id,)).fetchone()
            if row is None:
                raise ValueError("open position not found")
            direction = 1.0 if row["side"] == Side.BUY.value else -1.0
            pnl = ((exit_price - row["entry_price"]) * row["quantity"] * direction
                   - row["entry_fee"] - exit_fee)
            db.execute("""UPDATE positions SET status='closed',exit_price=?,exit_fee=?,
                closed_at=?,realized_pnl=?,exit_reason=? WHERE position_id=?""",
                (exit_price, exit_fee, timestamp.isoformat(), pnl, exit_reason, position_id))
        return pnl

    def process_candle_exits(self, symbol: str, open_price: float, high: float,
                             low: float, close: float, at: datetime | None = None,
                             fee_bps: float = 10.0, spread_bps: float = 2.0,
                             slippage_bps: float = 1.0,
                             max_holding_period: timedelta | None = None) -> list[ExitEvent]:
        """Close stop/target hits, or positions that exceed their holding limit.

        Stop-loss takes precedence over take-profit; either price exit takes
        precedence over the time exit. A time exit is simulated at candle close.
        """
        prices = (open_price, high, low, close)
        if any(not isfinite(value) or value <= 0 for value in prices):
            raise ValueError("OHLC prices must be positive and finite")
        if high < max(open_price, close, low) or low > min(open_price, close, high):
            raise ValueError("invalid OHLC candle geometry")
        if min(fee_bps, spread_bps, slippage_bps) < 0 or not all(
            isfinite(value) for value in (fee_bps, spread_bps, slippage_bps)
        ):
            raise ValueError("execution cost assumptions must be finite and non-negative")
        if max_holding_period is not None and max_holding_period <= timedelta(0):
            raise ValueError("max_holding_period must be positive")
        timestamp = self._utc(at)
        with self._connect() as db:
            rows = db.execute("""SELECT * FROM positions WHERE status='open'
                                 AND symbol=?""", (symbol,)).fetchall()
        events: list[ExitEvent] = []
        for row in rows:
            side = Side(row["side"])
            stop, target = row["stop_loss"], row["take_profit"]
            stop_hit = target_hit = False
            if stop is not None and target is not None:
                if side is Side.BUY:
                    stop_hit, target_hit = low <= stop, high >= target
                else:
                    stop_hit, target_hit = high >= stop, low <= target
            opened_at = datetime.fromisoformat(row["opened_at"])
            time_expired = (
                max_holding_period is not None
                and timestamp >= self._utc(opened_at) + max_holding_period
            )
            if not stop_hit and not target_hit and not time_expired:
                continue
            if stop_hit or target_hit:
                reason = "stop_loss" if stop_hit else "take_profit"
                level = stop if stop_hit else target
                if side is Side.BUY:
                    raw_exit = min(open_price, level) if reason == "stop_loss" else max(open_price, level)
                else:
                    raw_exit = max(open_price, level) if reason == "stop_loss" else min(open_price, level)
            else:
                reason = "max_holding_period"
                raw_exit = close
            direction = -1.0 if side is Side.BUY else 1.0
            adverse_cost = raw_exit * (spread_bps / 20_000 + slippage_bps / 10_000)
            exit_price = raw_exit + direction * adverse_cost
            fee = row["quantity"] * exit_price * fee_bps / 10_000
            pnl = self.close_position(
                row["position_id"], exit_price, fee, timestamp, exit_reason=reason
            )
            events.append(ExitEvent(row["position_id"], symbol, reason, exit_price,
                                    fee, pnl, timestamp))
        return events


    def update_trailing_stops(self, symbol: str, candle_high: float,
                              candle_low: float,
                              config: TrailingStopConfig | None = None) -> list[Position]:
        """Update surviving positions after a completed candle.

        The new stop is written only after process_candle_exits has evaluated
        the candle against the prior stop, so it cannot trigger retroactively
        inside the same candle. The tightened stop is effective next candle.
        """
        config = config or TrailingStopConfig()
        with self._connect() as db:
            rows = db.execute("""SELECT p.*, t.best_price, t.trailing_active,
                t.breakeven_active FROM positions p
                JOIN trailing_states t USING(position_id)
                WHERE p.status='open' AND p.symbol=?""", (symbol,)).fetchall()
            updated = []
            for row in rows:
                state = TrailingStopState(
                    side=Side(row["side"]), entry_price=row["entry_price"],
                    initial_stop=row["stop_loss"] if not row["breakeven_active"] else (
                        row["stop_loss"] if row["trailing_active"] else row["stop_loss"]
                    ),
                    stop_price=row["stop_loss"], best_price=row["best_price"],
                    trailing_active=bool(row["trailing_active"]),
                    breakeven_active=bool(row["breakeven_active"]),
                )
                # Preserve the original loss-side stop as the baseline. Once
                # moved, the current stop is already tighter and remains so.
                if state.side is Side.BUY:
                    baseline = min(state.stop_price, state.entry_price)
                else:
                    baseline = max(state.stop_price, state.entry_price)
                state = TrailingStopState(
                    state.side, state.entry_price, baseline, state.stop_price,
                    state.best_price, state.trailing_active, state.breakeven_active,
                )
                next_state = update_trailing_stop(state, candle_high, candle_low, config)
                db.execute("UPDATE positions SET stop_loss=? WHERE position_id=?",
                           (next_state.stop_price, row["position_id"]))
                db.execute("""UPDATE trailing_states SET best_price=?,
                    trailing_active=?, breakeven_active=? WHERE position_id=?""",
                    (next_state.best_price, int(next_state.trailing_active),
                     int(next_state.breakeven_active), row["position_id"]))
                updated.append(Position(
                    row["position_id"], row["symbol"], state.side, row["quantity"],
                    row["entry_price"], row["entry_fee"],
                    datetime.fromisoformat(row["opened_at"]), next_state.stop_price,
                    row["take_profit"],
                ))
        return updated

    def state(self, marks: dict[str, float] | None = None,
              at: datetime | None = None) -> PortfolioState:
        marks = marks or {}
        timestamp = self._utc(at)
        with self._connect() as db:
            starting = float(db.execute(
                "SELECT value FROM portfolio_meta WHERE key='starting_equity'").fetchone()[0])
            peak = float(db.execute(
                "SELECT value FROM portfolio_meta WHERE key='peak_equity'").fetchone()[0])
            closed = db.execute(
                "SELECT COALESCE(SUM(realized_pnl),0) FROM positions WHERE status='closed'"
            ).fetchone()[0]
            daily = db.execute("""SELECT COALESCE(SUM(realized_pnl),0) FROM positions
                WHERE status='closed' AND closed_at>=?""",
                (timestamp.replace(hour=0, minute=0, second=0, microsecond=0).isoformat(),)
            ).fetchone()[0]
            open_rows = db.execute("SELECT * FROM positions WHERE status='open'").fetchall()

        unrealized = 0.0
        for row in open_rows:
            mark = marks.get(row["symbol"])
            if mark is None:
                continue
            if not isfinite(mark) or mark <= 0:
                raise ValueError(f"invalid mark price for {row['symbol']}")
            direction = 1.0 if row["side"] == Side.BUY.value else -1.0
            unrealized += ((mark - row["entry_price"]) * row["quantity"] * direction
                           - row["entry_fee"])

        realized = float(closed)
        equity = starting + realized + unrealized
        peak = max(peak, equity)
        with self._connect() as db:
            db.execute("UPDATE portfolio_meta SET value=? WHERE key='peak_equity'", (peak,))
        drawdown = max(0.0, (peak - equity) / peak) if peak > 0 else 1.0
        # Conservative daily stop input: realized PnL closed today plus the full
        # mark-to-market PnL (including entry fees) on every currently open trade.
        daily_pnl = float(daily) + unrealized
        return PortfolioState(starting, realized, unrealized, equity, daily_pnl,
                              peak, drawdown, len(open_rows))

    def risk_snapshot(self, marks: dict[str, float] | None = None,
                      at: datetime | None = None) -> RiskSnapshot:
        state = self.state(marks, at)
        return RiskSnapshot(state.equity, state.daily_pnl,
                            state.current_drawdown, state.open_positions)

    def closed_trades(self):
        """Return closed paper trades in the format required by entry protections."""
        from .protections import ClosedTrade
        with self._connect() as db:
            rows = db.execute("""
                SELECT symbol,entry_price,quantity,opened_at,closed_at,
                       realized_pnl,exit_reason
                FROM positions WHERE status='closed' AND closed_at IS NOT NULL
                ORDER BY closed_at
            """).fetchall()
        return [
            ClosedTrade(
                symbol=row["symbol"],
                closed_at=datetime.fromisoformat(row["closed_at"]),
                net_profit_pct=(
                    row["realized_pnl"] / (row["entry_price"] * row["quantity"])
                    if row["entry_price"] * row["quantity"] else 0.0
                ),
                exit_reason=row["exit_reason"] or "manual",
            )
            for row in rows
        ]

    def open_positions(self) -> list[Position]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM positions WHERE status='open' ORDER BY opened_at").fetchall()
        return [Position(row["position_id"], row["symbol"], Side(row["side"]),
                         row["quantity"], row["entry_price"], row["entry_fee"],
                         datetime.fromisoformat(row["opened_at"]), row["stop_loss"],
                         row["take_profit"]) for row in rows]
