"""Closed-candle 4H CRT detection and optional key-level confluence."""
from dataclasses import dataclass, field


@dataclass
class CRTSetup:
    direction: str
    c1_time: int
    c2_time: int
    crt_high: float
    crt_low: float
    equilibrium: float
    key_levels: list = field(default_factory=list)
    confluence_valid: bool = False


def detect_crt(closed_frame):
    """Detect a CRT from the latest two fully closed candles.

    C2 must close strictly inside C1's range and sweep exactly one side.
    A candle that sweeps both sides is ambiguous and is rejected.
    """
    if len(closed_frame) < 2:
        return None
    c1, c2 = closed_frame.iloc[-2], closed_frame.iloc[-1]
    hi, lo = float(c1.high), float(c1.low)
    c2_close = float(c2.close)
    if not lo < c2_close < hi:
        return None
    swept_low = float(c2.low) < lo
    swept_high = float(c2.high) > hi
    if swept_low == swept_high:
        return None
    direction = "long" if swept_low else "short"
    return CRTSetup(
        direction, int(c1.time), int(c2.time), hi, lo, (hi + lo) / 2
    )


def detect_crt_with_confluence(closed_frame, swing_lookback=20):
    """Detect CRT and annotate touched pre-existing 4H key levels.

    Key levels are informational confluence; absence of a level does not
    silently invalidate an otherwise valid CRT.
    """
    setup = detect_crt(closed_frame)
    if setup is None:
        return None
    from strategy.key_levels import detect_key_levels, confluence_summary

    pre_c1 = closed_frame.iloc[:-2]
    c1, c2 = closed_frame.iloc[-2], closed_frame.iloc[-1]
    levels = detect_key_levels(pre_c1, c1, c2, swing_lookback=swing_lookback)
    summary = confluence_summary(levels)
    setup.key_levels = summary["levels"]
    setup.confluence_valid = summary["valid"]
    return setup


def setup_id(symbol, setup):
    return f"{symbol}:{setup.direction}:{setup.c1_time}:{setup.c2_time}"
