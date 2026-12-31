"""Two-closed-candle CRT detector."""
from dataclasses import dataclass

@dataclass
class CRTSetup:
    direction:str
    c1_time:int
    c2_time:int
    crt_high:float
    crt_low:float
    equilibrium:float

def detect_crt(closed_frame):
    if len(closed_frame)<2:
        return None
    c1,c2=closed_frame.iloc[-2],closed_frame.iloc[-1]
    hi,lo=float(c1.high),float(c1.low)
    if not lo<float(c2.close)<hi:
        return None
    direction="long" if float(c2.low)<lo else "short" if float(c2.high)>hi else None
    if direction is None:
        return None
    return CRTSetup(direction,int(c1.time),int(c2.time),hi,lo,(hi+lo)/2)

def setup_id(symbol,setup):
    return f"{symbol}:{setup.direction}:{setup.c1_time}:{setup.c2_time}"
