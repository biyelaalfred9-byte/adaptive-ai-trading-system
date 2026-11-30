from .base import MarketDataProvider
from .models import Candle
from trading_system.market_data_validation import Candle as ValidationCandle
from trading_system.market_data_validation import validate_candles


class MarketDataService:
    def __init__(self, crypto: MarketDataProvider | None = None,
                 forex: MarketDataProvider | None = None):
        self.providers = {"crypto": crypto, "forex": forex}

    def candles(self, market: str, symbol: str, timeframe: str = "1h",
                limit: int = 100) -> list[Candle]:
        provider = self.providers.get(market.lower())
        if provider is None:
            raise ValueError(f"No provider configured for market: {market}")
        candles = provider.fetch_candles(symbol, timeframe, limit)
        if any(candles[i].timestamp >= candles[i + 1].timestamp
               for i in range(len(candles) - 1)):
            raise ValueError("provider returned duplicate or unordered candle timestamps")

        # Validate feed values before they can be stored or reach strategy logic.
        quality = validate_candles([
            ValidationCandle(c.timestamp, c.open, c.high, c.low, c.close, c.volume)
            for c in candles
        ])
        if not quality.valid:
            codes = sorted({issue.code for issue in quality.issues})
            raise ValueError(
                "provider returned invalid OHLCV data: " + ", ".join(codes)
            )
        return candles
