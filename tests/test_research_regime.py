from datetime import datetime, timedelta, timezone

from trading_system.domain import Market, Side, Signal
from trading_system.market_data.models import Candle
from trading_system.market_regime import Regime
from trading_system.research_regime import RegimeFilteredStrategy, regime_comparison_strategies


class FixedBuy:
    name = "fixed_buy"

    def generate(self, candles):
        last = candles[-1]
        return Signal(
            market=Market.CRYPTO, symbol=last.symbol, side=Side.BUY,
            confidence=0.8, stop_loss=last.close * 0.99,
            take_profit=last.close * 1.02,
            rationale="trend_following: fixed test signal",
            created_at=last.timestamp,
        )


def candles_from_closes(closes):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    return [
        Candle("crypto", "BTC/USDT", "1h", start + timedelta(hours=i),
               value, value * 1.001, value * 0.999, value, 10)
        for i, value in enumerate(closes)
    ]


def test_regime_filtered_wrapper_accepts_aligned_uptrend_signal():
    closes = [100 + i for i in range(60)]
    wrapped = RegimeFilteredStrategy(FixedBuy(), lookback=48, periods_per_year=1)
    assert wrapped.generate(candles_from_closes(closes)) is not None


def test_regime_filtered_wrapper_rejects_countertrend_signal():
    class FixedSell(FixedBuy):
        def generate(self, candles):
            signal = super().generate(candles)
            return Signal(
                market=signal.market, symbol=signal.symbol, side=Side.SELL,
                confidence=signal.confidence, stop_loss=signal.stop_loss * 1.02,
                take_profit=signal.take_profit * 0.98,
                rationale="trend_following: fixed countertrend test",
                created_at=signal.created_at,
            )

    wrapped = RegimeFilteredStrategy(FixedSell(), lookback=48, periods_per_year=1)
    assert wrapped.generate(candles_from_closes([100 + i for i in range(60)])) is None


def test_comparison_keeps_baseline_and_adds_paired_variant():
    paired = regime_comparison_strategies([FixedBuy()])
    assert [strategy.name for strategy in paired] == [
        "fixed_buy", "fixed_buy_regime_filtered"
    ]
