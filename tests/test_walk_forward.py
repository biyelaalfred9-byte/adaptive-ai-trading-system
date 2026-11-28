import pytest
from trading_system.walk_forward import FoldMetrics, qualify_walk_forward, rolling_walk_forward_splits

def test_splits_are_chronological_and_non_overlapping():
    splits=rolling_walk_forward_splits(100,train_size=50,test_size=10,step_size=10)
    assert splits[0].train_end == splits[0].test_start
    assert splits[0].test_end == splits[1].train_start + 50

def test_qualification_requires_each_fold_to_hold_up():
    folds=[FoldMetrics(20,1.4,.03,.02),FoldMetrics(20,1.2,.01,.03)]
    assert qualify_walk_forward(folds,min_trades=30).qualified
    weak=[folds[0],FoldMetrics(20,.8,.02,.02)]
    assert not qualify_walk_forward(weak,min_trades=30).qualified

def test_rejects_invalid_metrics():
    with pytest.raises(ValueError):
        qualify_walk_forward([FoldMetrics(1,-1,.1,.02)])
