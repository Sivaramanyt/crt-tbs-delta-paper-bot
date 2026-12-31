import pandas as pd
from strategy.crt import detect_crt

def make(rows):
    return pd.DataFrame(rows,columns=["time","open","high","low","close","volume"])

def test_bullish_crt():
    s=detect_crt(make([[1,10,12,8,11,1],[2,9,11,7,9,1]]))
    assert s.direction=="long" and s.equilibrium==10

def test_bearish_crt():
    s=detect_crt(make([[1,10,12,8,9,1],[2,11,13,9,11,1]]))
    assert s.direction=="short"

def test_close_outside_range_rejected():
    assert detect_crt(make([[1,10,12,8,9,1],[2,12,14,9,13,1]])) is None

def test_dual_sweep_is_ambiguous_and_rejected():
    # C2 trades above C1 high and below C1 low, then closes inside.
    assert detect_crt(make([[1,10,12,8,11,1],[2,9,13,7,10,1]])) is None
