import pandas as pd
from strategy.key_levels import detect_key_levels, confluence_summary

def test_fvg_zone_touched_by_crt_candle():
    # Gap from candle 0 high=10 to candle 2 low=11, with candle 3 touching it.
    rows=[
        [1,9,10,8,9,1],
        [2,10,12,9,11,1],
        [3,12,13,11,12,1],
        [4,11,12,10.5,11,1],
        [5,10.8,11.5,10,11,1],
        [6,11,11.5,10.5,11,1],
        [7,11,11.5,10.5,11,1],
        [8,11,11.5,10.5,11,1],
        [9,11,11.5,10.5,11,1],
        [10,11,11.5,10.5,11,1],
    ]
    f=pd.DataFrame(rows,columns=["time","open","high","low","close","volume"])
    c1=pd.Series({"time":11,"open":11,"high":12,"low":10.8,"close":11.2,"volume":1})
    c2=pd.Series({"time":12,"open":11,"high":11.5,"low":10.7,"close":11.1,"volume":1})
    levels=detect_key_levels(f,c1,c2,swing_lookback=10)
    assert any(x.kind=="fvg" and x.direction=="long" for x in levels)
    assert confluence_summary(levels)["valid"]

def test_no_touch_means_no_confluence():
    rows=[[i,10,11,9,10,1] for i in range(12)]
    f=pd.DataFrame(rows,columns=["time","open","high","low","close","volume"])
    c1=pd.Series({"time":13,"open":20,"high":21,"low":19,"close":20,"volume":1})
    c2=pd.Series({"time":14,"open":20,"high":21,"low":19,"close":20,"volume":1})
    assert detect_key_levels(f,c1,c2,swing_lookback=10)==[]
