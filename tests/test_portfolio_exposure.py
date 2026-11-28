import pytest
from trading_system.portfolio_exposure import ExposurePosition, PortfolioExposureGuard

def test_correlated_exposure_blocks_concentrated_new_position():
    guard = PortfolioExposureGuard(max_fraction=.30, correlation_threshold=.75)
    result = guard.evaluate(equity=1000, candidate=ExposurePosition("SOL", 150),
        positions=[ExposurePosition("ETH", 200)], correlations={("SOL", "ETH"):.9})
    assert not result.accepted and result.correlated_notional == 350

def test_uncorrelated_position_not_added_to_cluster():
    result = PortfolioExposureGuard().evaluate(equity=1000,
        candidate=ExposurePosition("BTC", 100), positions=[ExposurePosition("X", 250)],
        correlations={("BTC", "X"):.1})
    assert result.accepted and result.correlated_notional == 100

def test_bad_correlation_rejected():
    with pytest.raises(ValueError):
        PortfolioExposureGuard().evaluate(equity=1000, candidate=ExposurePosition("A", 1),
            positions=[ExposurePosition("B", 1)], correlations={("A","B"):1.5})
