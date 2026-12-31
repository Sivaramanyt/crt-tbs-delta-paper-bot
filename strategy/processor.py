"""Deterministic detection pass for active CRT setups and TBS observations.

This phase journals setups and TBS candidates. It deliberately does not
create entries: the exact screenshot-level missed-entry/fill transition
still needs confirmation before 5M fallback timing can be automated.
"""
from dataclasses import asdict
import pandas as pd

from strategy.crt import detect_crt_with_confluence, setup_id
from strategy.tbs import detect_tbs

FOUR_HOURS = 14_400


def active_crt_setups(symbol, candles_4h, now_epoch):
    """Return CRTs whose C2 has closed and whose following 4H window is active."""
    if len(candles_4h) < 2:
        return []
    frame = candles_4h.sort_values("time").drop_duplicates("time").reset_index(drop=True)
    found = []
    for index in range(1, len(frame)):
        pair = frame.iloc[index - 1:index + 1].reset_index(drop=True)
        c2_open = int(pair.iloc[-1].time)
        active_from = c2_open + FOUR_HOURS
        active_until = active_from + FOUR_HOURS
        if not active_from <= int(now_epoch) < active_until:
            continue
        setup = detect_crt_with_confluence(pair)
        if setup is None:
            continue
        found.append({
            "setup_id": setup_id(symbol, setup),
            "symbol": symbol,
            "direction": setup.direction,
            "c1_time": setup.c1_time,
            "c2_time": setup.c2_time,
            "crt_high": setup.crt_high,
            "crt_low": setup.crt_low,
            "equilibrium": setup.equilibrium,
            "active_from": active_from,
            "active_until": active_until,
            "key_levels": setup.key_levels,
            "confluence_valid": setup.confluence_valid,
            "status": "active",
        })
    return found


def tbs_candidates(setup, candles, timeframe):
    """Find closed TBS sweep-and-reclaim candles inside the active CRT window."""
    if timeframe not in ("15m", "5m"):
        raise ValueError("timeframe must be '15m' or '5m'")
    frame = candles.sort_values("time").drop_duplicates("time")
    candidates = []
    for row in frame.itertuples(index=False):
        candle_time = int(row.time)
        if not setup["active_from"] <= candle_time < setup["active_until"]:
            continue
        tbs = detect_tbs(
            row, setup["direction"], setup["crt_high"], setup["crt_low"]
        )
        if tbs is None:
            continue
        candidates.append({
            "candidate_id": f'{setup["setup_id"]}:{timeframe}:{tbs.time}',
            "setup_id": setup["setup_id"],
            "symbol": setup["symbol"],
            "timeframe": timeframe,
            "direction": tbs.direction,
            "time": tbs.time,
            "high": tbs.high,
            "low": tbs.low,
            "close": tbs.close,
            "crt_high": tbs.crt_high,
            "crt_low": tbs.crt_low,
            "status": "candidate_only",
        })
    return candidates
