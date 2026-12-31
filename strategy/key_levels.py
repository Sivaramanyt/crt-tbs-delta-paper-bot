"""Closed-candle 4H key-level confluence detection.

All rows must be closed and ordered oldest-to-newest. Swing candidates are
drawn only from the lookback before C1; the C1/C2 CRT candles are tested
against those pre-existing levels/zones. This avoids using future candles.
"""
from dataclasses import dataclass, asdict

@dataclass(frozen=True)
class KeyLevel:
    kind: str
    direction: str
    low: float
    high: float
    source_time: int
    detail: str

    def touched_by(self, candle):
        return float(candle.low) <= self.high and float(candle.high) >= self.low

def _body(c):
    return abs(float(c.close) - float(c.open))

def _wick_body_ratio(c, direction):
    body = _body(c)
    if body <= 0:
        return float("inf")
    if direction == "long":
        wick = min(float(c.open), float(c.close)) - float(c.low)
    else:
        wick = float(c.high) - max(float(c.open), float(c.close))
    return max(0.0, wick) / body

def _pivot(frame, i, side):
    # 3-candle confirmed pivot; right-hand confirmation candle is already closed.
    p = float(frame.iloc[i][side])
    left, right = frame.iloc[i-1], frame.iloc[i+1]
    if side == "high":
        return p > float(left.high) and p >= float(right.high)
    return p < float(left.low) and p <= float(right.low)

def detect_key_levels(pre_c1, c1, c2, swing_lookback=20, rejection_ratio=0.40):
    """Return touched, pre-existing confluence levels for a CRT pair.

    pre_c1 must contain only candles strictly before C1. Last 10-20 are used.
    A CRT is confluence-valid when C1 or C2 intersects at least one returned
    level. FVG/OB/swing/rejection levels are individually identified.
    """
    if swing_lookback < 10 or swing_lookback > 20:
        raise ValueError("swing_lookback must be between 10 and 20")
    if len(pre_c1) < 3:
        return []
    hist = pre_c1.tail(swing_lookback).reset_index(drop=True)
    levels = []
    # Confirmed swing extremes from the lookback; require pivot's right candle.
    for i in range(1, len(hist)-1):
        row = hist.iloc[i]
        t = int(row.time)
        if _pivot(hist, i, "high"):
            price = float(row.high)
            levels.append(KeyLevel("swing_high", "short", price, price, t, "confirmed_3_candle_pivot"))
            if _wick_body_ratio(row, "short") > rejection_ratio:
                levels.append(KeyLevel("rejection_block", "short", price, price, t, "upper_wick_gt_40pct_body"))
        if _pivot(hist, i, "low"):
            price = float(row.low)
            levels.append(KeyLevel("swing_low", "long", price, price, t, "confirmed_3_candle_pivot"))
            if _wick_body_ratio(row, "long") > rejection_ratio:
                levels.append(KeyLevel("rejection_block", "long", price, price, t, "lower_wick_gt_40pct_body"))
    # Three-candle FVGs formed entirely before C1.
    for i in range(2, len(hist)):
        a, c = hist.iloc[i-2], hist.iloc[i]
        t = int(c.time)
        if float(c.low) > float(a.high):
            levels.append(KeyLevel("fvg", "long", float(a.high), float(c.low), t, "bullish_three_candle_gap"))
        if float(c.high) < float(a.low):
            levels.append(KeyLevel("fvg", "short", float(c.high), float(a.low), t, "bearish_three_candle_gap"))
    # Order block: last opposite candle before a displacement candle that
    # closes beyond a prior confirmed swing; displacement body >= 1.5x prior
    # ten-body mean. Full wick-to-wick zone is retained.
    for i in range(10, len(hist)):
        d = hist.iloc[i]
        prior = hist.iloc[max(0, i-10):i]
        avg_body = sum(_body(x) for _, x in prior.iterrows()) / max(1, len(prior))
        if avg_body <= 0 or _body(d) < 1.5 * avg_body:
            continue
        prior_high = max(float(x) for x in prior.high)
        prior_low = min(float(x) for x in prior.low)
        direction = "long" if float(d.close) > prior_high else "short" if float(d.close) < prior_low else None
        if direction is None:
            continue
        ob = None
        for j in range(i-1, max(-1, i-6), -1):
            candidate = hist.iloc[j]
            opposite = (direction == "long" and float(candidate.close) < float(candidate.open)) or (direction == "short" and float(candidate.close) > float(candidate.open))
            if opposite:
                ob = candidate
                break
        if ob is not None:
            levels.append(KeyLevel("order_block", direction, float(ob.low), float(ob.high), int(ob.time), "opposite_candle_before_displacement_and_bos"))
    # Only return zones that C1 or C2 actually touches/mitigates.
    return [level for level in levels if level.touched_by(c1) or level.touched_by(c2)]

def confluence_summary(levels):
    return {
        "valid": bool(levels),
        "count": len(levels),
        "types": sorted({x.kind for x in levels}),
        "levels": [asdict(x) for x in levels],
    }
