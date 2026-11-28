import pytest
from trading_system.market_regime import Regime, classify_market_regime

def test_insufficient_data():
    assert classify_market_regime([1,2]).regime is Regime.INSUFFICIENT_DATA

def test_smooth_uptrend_classified():
    result=classify_market_regime([100,101,102,103,104,105], periods_per_year=1)
    assert result.regime is Regime.TRENDING_UP

def test_flat_market_classified_ranging():
    assert classify_market_regime([100]*10, periods_per_year=1).regime is Regime.RANGING

def test_high_volatility_takes_precedence():
    result=classify_market_regime([100,110,90,112,88,115], high_volatility_threshold=.01)
    assert result.regime is Regime.HIGH_VOLATILITY

def test_bad_price_rejected():
    with pytest.raises(ValueError): classify_market_regime([100,0,101])
