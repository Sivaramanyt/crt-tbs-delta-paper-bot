import pandas as pd
from strategy.tbs import detect_tbs, model1_confirmation


def candle(time, open_, high, low, close):
    return pd.Series({"time": time, "open": open_, "high": high,
                      "low": low, "close": close, "volume": 1})


def test_bullish_tbs_and_model1_confirmation():
    tbs = detect_tbs(candle(10, 90.5, 92, 89, 91), "long", 100, 90)
    assert tbs is not None
    signal = model1_confirmation(tbs, candle(11, 91, 93, 90.5, 92.5))
    assert signal is not None
    assert signal.direction == "long"
    assert signal.entry == 92.5
    assert signal.stop == 89
    assert signal.target == 100
    assert signal.rr >= 2


def test_bearish_tbs_and_model1_confirmation():
    tbs = detect_tbs(candle(10, 99.5, 101, 98, 99), "short", 100, 90)
    assert tbs is not None
    signal = model1_confirmation(tbs, candle(11, 99, 99.5, 97, 97.5))
    assert signal is not None
    assert signal.direction == "short"
    assert signal.stop == 101
    assert signal.target == 90


def test_tbs_requires_sweep_and_close_back_inside():
    assert detect_tbs(candle(10, 90.5, 92, 89, 89.5), "long", 100, 90) is None
    assert detect_tbs(candle(10, 95, 101, 94, 99), "long", 100, 90) is None


def test_model1_rejects_wrong_close_and_less_than_two_r():
    tbs = detect_tbs(candle(10, 90.5, 92, 89, 91), "long", 100, 90)
    assert model1_confirmation(tbs, candle(11, 91, 92, 90, 92)) is None
    assert model1_confirmation(tbs, candle(11, 91, 94, 90, 93)) is None


def test_confirmation_must_be_after_tbs():
    tbs = detect_tbs(candle(10, 90.5, 92, 89, 91), "long", 100, 90)
    assert model1_confirmation(tbs, candle(10, 91, 94, 90, 93)) is None
