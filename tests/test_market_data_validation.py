from datetime import datetime, timedelta, timezone
from trading_system.market_data_validation import Candle, validate_candles

T=datetime(2026,1,1,tzinfo=timezone.utc)
def candle(i, **kw):
    values=dict(open=10,high=12,low=9,close=11,volume=5)
    values.update(kw)
    return Candle(T+timedelta(hours=i), **values)

def test_valid_sequence_passes():
    assert validate_candles([candle(0),candle(1)], expected_interval=timedelta(hours=1)).valid

def test_gap_and_duplicate_are_flagged():
    report=validate_candles([candle(0),candle(2),candle(2)], expected_interval=timedelta(hours=1))
    assert {x.code for x in report.issues} == {"missing_candles","duplicate_timestamp"}

def test_invalid_ohlc_and_negative_volume_flagged():
    report=validate_candles([candle(0,high=10,low=12,volume=-1)])
    assert not report.valid
    assert {"invalid_ohlc","invalid_value"} <= {x.code for x in report.issues}

def test_naive_timestamp_flagged():
    c=Candle(datetime(2026,1,1),10,12,9,11,1)
    assert "naive_timestamp" in {x.code for x in validate_candles([c]).issues}
