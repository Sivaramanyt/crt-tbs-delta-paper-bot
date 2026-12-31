"""TBS sweep and Model #1 close-confirmation rules.

This first-pass rule follows the accepted screenshot summary:
- Long: price sweeps below the active CRT low and closes back inside the CRT range.
- Short: price sweeps above the active CRT high and closes back inside the CRT range.
- Model #1 confirmation: a later fully closed candle closes beyond the TBS candle
  high (long) or low (short). Entry is at that confirmation close; stop is
  beyond the TBS extreme; target is the opposite CRT boundary.
Only closed candles should be passed to these functions.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class TBSSetup:
    direction: str
    time: int
    high: float
    low: float
    close: float
    crt_high: float
    crt_low: float


@dataclass(frozen=True)
class Model1Signal:
    direction: str
    entry: float
    stop: float
    target: float
    risk_per_unit: float
    reward_per_unit: float
    rr: float
    confirmation_time: int


def detect_tbs(candle, direction, crt_high, crt_low):
    """Return a TBS candle only when it sweeps the matching CRT boundary
    and closes back within the CRT range. Dual-boundary sweeps are rejected.
    """
    if direction not in ("long", "short"):
        raise ValueError("direction must be 'long' or 'short'")
    hi, lo = float(candle.high), float(candle.low)
    close = float(candle.close)
    crt_high, crt_low = float(crt_high), float(crt_low)
    if crt_high <= crt_low or hi < lo or not lo <= close <= hi:
        return None
    swept_low, swept_high = lo < crt_low, hi > crt_high
    if swept_low and swept_high:
        return None
    if direction == "long":
        valid = swept_low and crt_low < close < crt_high
    else:
        valid = swept_high and crt_low < close < crt_high
    if not valid:
        return None
    return TBSSetup(direction, int(candle.time), hi, lo, close, crt_high, crt_low)


def model1_confirmation(tbs, confirmation_candle, min_rr=2.0):
    """Create a conservative Model #1 signal from a closed breakout candle.

    If the opposite CRT boundary is less than min_rr away, reject the setup
    rather than changing the target or overstating its reward/risk.
    """
    if min_rr <= 0:
        raise ValueError("min_rr must be positive")
    close = float(confirmation_candle.close)
    if int(confirmation_candle.time) <= tbs.time:
        return None
    if tbs.direction == "long":
        if close <= tbs.high:
            return None
        entry, stop, target = close, tbs.low, tbs.crt_high
        risk, reward = entry - stop, target - entry
    else:
        if close >= tbs.low:
            return None
        entry, stop, target = close, tbs.high, tbs.crt_low
        risk, reward = stop - entry, entry - target
    if risk <= 0 or reward <= 0:
        return None
    rr = reward / risk
    if rr < min_rr:
        return None
    return Model1Signal(
        tbs.direction, entry, stop, target, risk, reward, rr,
        int(confirmation_candle.time)
    )
