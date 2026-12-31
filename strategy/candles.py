"""Candle normalization and strict closed-candle filtering."""
import pandas as pd
REQUIRED={"time","open","high","low","close","volume"}

def normalize_candles(rows):
    if isinstance(rows,dict):
        rows=rows.get("candles",rows.get("result",[]))
    f=pd.DataFrame(rows)
    if f.empty:
        return f
    if "time" not in f and "timestamp" in f:
        f=f.rename(columns={"timestamp":"time"})
    missing=REQUIRED-set(f.columns)
    if missing:
        raise ValueError(f"Missing candle fields: {sorted(missing)}")
    for c in REQUIRED:
        f[c]=pd.to_numeric(f[c],errors="coerce")
    f=f.dropna(subset=list(REQUIRED)).drop_duplicates("time").sort_values("time").reset_index(drop=True)
    if (f.high<f.low).any():
        raise ValueError("Invalid candle high/low")
    return f

def closed_candles(frame,now_epoch,interval_seconds):
    if interval_seconds<=0:
        raise ValueError("interval_seconds must be positive")
    # Candle timestamp is its open time; only include candles whose close time has passed.
    cutoff=int(now_epoch)-int(interval_seconds)
    return frame.loc[frame.time<=cutoff].reset_index(drop=True)
