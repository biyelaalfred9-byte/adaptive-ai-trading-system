"""Deterministic simulated order/fill lifecycle; no exchange connectivity."""
from __future__ import annotations
from dataclasses import dataclass
from enum import Enum
from math import isfinite

class OrderStatus(str, Enum):
    PENDING = "pending"
    PARTIALLY_FILLED = "partially_filled"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"

@dataclass(frozen=True)
class Fill:
    quantity: float
    price: float
    fee: float = 0.0

@dataclass(frozen=True)
class OrderState:
    order_id: str
    requested_quantity: float
    filled_quantity: float = 0.0
    average_fill_price: float = 0.0
    fees_paid: float = 0.0
    status: OrderStatus = OrderStatus.PENDING

    def apply_fill(self, fill: Fill) -> "OrderState":
        if self.status not in (OrderStatus.PENDING, OrderStatus.PARTIALLY_FILLED):
            raise ValueError("cannot fill a terminal order")
        if not self.order_id or not isfinite(self.requested_quantity) or self.requested_quantity <= 0:
            raise ValueError("order requires id and positive finite requested quantity")
        if any(not isfinite(v) for v in (fill.quantity, fill.price, fill.fee)):
            raise ValueError("fill values must be finite")
        if fill.quantity <= 0 or fill.price <= 0 or fill.fee < 0:
            raise ValueError("fill quantity/price must be positive and fee non-negative")
        new_qty = self.filled_quantity + fill.quantity
        if new_qty > self.requested_quantity + 1e-12:
            raise ValueError("fill would exceed requested quantity")
        avg = ((self.filled_quantity * self.average_fill_price) +
               (fill.quantity * fill.price)) / new_qty
        status = OrderStatus.FILLED if new_qty >= self.requested_quantity - 1e-12 else OrderStatus.PARTIALLY_FILLED
        return OrderState(self.order_id, self.requested_quantity, new_qty, avg,
                          self.fees_paid + fill.fee, status)

    def cancel(self) -> "OrderState":
        if self.status not in (OrderStatus.PENDING, OrderStatus.PARTIALLY_FILLED):
            raise ValueError("only open orders can be cancelled")
        from dataclasses import replace
        return replace(self, status=OrderStatus.CANCELLED)

    def reject(self) -> "OrderState":
        if self.status is not OrderStatus.PENDING or self.filled_quantity:
            raise ValueError("only unfilled pending orders can be rejected")
        from dataclasses import replace
        return replace(self, status=OrderStatus.REJECTED)
