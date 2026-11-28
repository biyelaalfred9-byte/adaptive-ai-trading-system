import pytest
from trading_system.execution.fill_manager import Fill, OrderState, OrderStatus

def test_partial_fills_accumulate_weighted_average_and_fees():
    order=OrderState("x", 3).apply_fill(Fill(1,100,.1))
    order=order.apply_fill(Fill(2,103,.2))
    assert order.status is OrderStatus.FILLED
    assert order.average_fill_price == pytest.approx(102)
    assert order.fees_paid == pytest.approx(.3)

def test_overfill_and_terminal_fill_rejected():
    with pytest.raises(ValueError): OrderState("x",1).apply_fill(Fill(2,100))
    filled=OrderState("x",1).apply_fill(Fill(1,100))
    with pytest.raises(ValueError): filled.apply_fill(Fill(1,100))

def test_partial_order_can_be_cancelled():
    order=OrderState("x",2).apply_fill(Fill(1,100)).cancel()
    assert order.status is OrderStatus.CANCELLED and order.filled_quantity == 1

def test_invalid_fill_rejected():
    with pytest.raises(ValueError): OrderState("x",1).apply_fill(Fill(1,0))
