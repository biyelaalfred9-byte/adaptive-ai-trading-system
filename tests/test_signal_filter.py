from datetime import datetime, timezone

from trading_system.domain import Market, Side, Signal
from trading_system.market_regime import Regime
from trading_system.signal_filter import RegimeAwareSignalFilter, SignalFilterConfig


def make_signal(side=Side.BUY, confidence=0.8, rationale="trend_following: test"):
    return Signal(
        market=Market.CRYPTO, symbol="BTC/USDT", side=side,
        confidence=confidence, stop_loss=95, take_profit=110,
        rationale=rationale, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )


def test_uptrend_keeps_buy_and_rejects_sell():
    result = RegimeAwareSignalFilter().apply(
        [make_signal(Side.BUY), make_signal(Side.SELL)], Regime.TRENDING_UP
    )
    assert len(result.accepted) == 1
    assert result.accepted[0].side is Side.BUY
    assert len(result.rejected) == 1
    assert "counter_trend_signal" in result.reasons[0]


def test_ranging_regime_only_keeps_mean_reversion():
    result = RegimeAwareSignalFilter().apply(
        [make_signal(rationale="mean_reversion: RSI low"),
         make_signal(rationale="momentum: strong")],
        Regime.RANGING,
    )
    assert len(result.accepted) == 1
    assert result.accepted[0].rationale.startswith("mean_reversion:")
    assert len(result.rejected) == 1


def test_high_volatility_blocks_signals_by_default():
    result = RegimeAwareSignalFilter().apply(
        [make_signal()], Regime.HIGH_VOLATILITY
    )
    assert not result.accepted
    assert len(result.rejected) == 1


def test_confidence_floor_is_applied():
    result = RegimeAwareSignalFilter(SignalFilterConfig(min_confidence=0.75)).apply(
        [make_signal(confidence=0.74)], Regime.TRENDING_UP
    )
    assert not result.accepted
    assert "confidence_below_minimum" in result.reasons[0]
