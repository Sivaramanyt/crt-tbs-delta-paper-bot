"""Deterministic CRT/TBS detection and paper-entry candidate processing.

The caller owns the persisted 15M-primary -> 5M-fallback lifecycle. This
module only evaluates closed candles and never submits exchange orders.
"""
from dataclasses import asdict
import pandas as pd

from strategy.crt import detect_crt_with_confluence, setup_id
from strategy.tbs import detect_tbs

FOUR_HOURS = 14_400


TIMEFRAME_SECONDS = {"15m": 900, "5m": 300}


def candles_after_checkpoint(candles, timeframe, active_from, active_until, last_processed_time=None):
    """Return only the contiguous closed-candle prefix after a setup cursor.

    A missing candle stops advancement; later candles are not silently skipped.
    The checkpoint stores candle open timestamps.
    """
    if timeframe not in TIMEFRAME_SECONDS:
        raise ValueError("timeframe must be '15m' or '5m'")
    interval = TIMEFRAME_SECONDS[timeframe]
    if candles.empty:
        return pd.DataFrame(columns=candles.columns)
    expected = int(active_from) if last_processed_time is None else int(last_processed_time) + interval
    frame = candles.sort_values("time").drop_duplicates("time")
    processed = []
    for row in frame.itertuples(index=False):
        candle_time = int(row.time)
        if candle_time < expected:
            continue
        if candle_time >= int(active_until):
            break
        if candle_time != expected:
            break
        processed.append(row._asdict())
        expected += interval
    return pd.DataFrame(processed, columns=frame.columns)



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


def model1_candidates(setup, tbs_frame, confirmation_frame, timeframe="15m", min_rr=2.0):
    """Journal only the earliest qualifying primary Model #1 signal per CRT setup.

    Review-only candidates; no fills or positions. The close-beyond-extreme
    rule is provisional pending screenshot verification. No 5M fallback.
    """
    from strategy.tbs import model1_confirmation

    if timeframe != "15m":
        raise ValueError("Only the 15m primary Model #1 scan is enabled")
    if tbs_frame.empty or confirmation_frame.empty:
        return []
    confirmations = confirmation_frame.sort_values("time").drop_duplicates("time")
    found = []
    rows = tbs_frame.sort_values("time").drop_duplicates("time")
    for row in rows.itertuples(index=False):
        if not setup["active_from"] <= int(row.time) < setup["active_until"]:
            continue
        tbs = detect_tbs(row, setup["direction"], setup["crt_high"], setup["crt_low"])
        if tbs is None:
            continue
        for confirm in confirmations.itertuples(index=False):
            confirm_time = int(confirm.time)
            if confirm_time <= tbs.time:
                continue
            if not setup["active_from"] <= confirm_time < setup["active_until"]:
                continue
            signal = model1_confirmation(tbs, confirm, min_rr=min_rr)
            if signal is None:
                continue
            found.append({
                "signal_candidate_id": f'{setup["setup_id"]}:15m:model1:{tbs.time}:{signal.confirmation_time}',
                "setup_id": setup["setup_id"],
                "symbol": setup["symbol"],
                "source_timeframe": "15m",
                "direction": signal.direction,
                "tbs_time": tbs.time,
                "confirmation_time": signal.confirmation_time,
                "entry_reference": signal.entry,
                "stop_reference": signal.stop,
                "target_reference": signal.target,
                "risk_per_unit": signal.risk_per_unit,
                "reward_per_unit": signal.reward_per_unit,
                "rr": signal.rr,
                "status": "signal_candidate_only",
                "entry_stage": "15m_primary",
                "rule_version": "provisional_close_beyond_tbs_extreme_v1",
            })
            # First valid primary signal in candle order wins this CRT.
            return found
    return found

def model1_diagnostic(setup, tbs_frame, confirmation_frame, timeframe="15m", min_rr=2.0):
    """Explain Model #1 using the exact confirmation function used by signals."""
    from strategy.tbs import model1_confirmation

    if timeframe != "15m":
        raise ValueError("Diagnostics currently evaluate only the 15m primary setup")
    if tbs_frame.empty:
        return None
    rows = tbs_frame.sort_values("time").drop_duplicates("time")
    row = rows.iloc[0]
    tbs = detect_tbs(row, setup["direction"], setup["crt_high"], setup["crt_low"])
    if tbs is None:
        return None
    later = [
        candle for candle in confirmation_frame.sort_values("time").drop_duplicates("time").itertuples(index=False)
        if tbs.time < int(candle.time) < int(setup["active_until"])
    ]
    base = {
        "setup_id": setup["setup_id"], "symbol": setup["symbol"],
        "source_timeframe": "15m", "tbs_time": int(tbs.time),
        "direction": tbs.direction, "tbs_high": float(tbs.high),
        "tbs_low": float(tbs.low),
        "crt_target": float(tbs.crt_low if tbs.direction == "short" else tbs.crt_high),
        "confirmation_candles_evaluated": len(later),
        "min_rr_required": float(min_rr),
        "five_minute_fallback_status": "not_enabled",
    }
    if not later:
        return {**base, "status": "waiting", "reason": "no_later_closed_15m_candle"}

    # Do not reimplement breakout or RR rules here. The signal generator and
    # diagnostic must agree because both call model1_confirmation().
    low_rr = None
    for candle in later:
        signal = model1_confirmation(tbs, candle, min_rr=min_rr)
        if signal is not None:
            return {
                **base, "status": "qualified",
                "reason": "confirmation_and_minimum_rr_passed",
                "best_confirmation_time": signal.confirmation_time,
                "best_confirmation_close": float(signal.entry),
                "best_rr": round(float(signal.rr), 6),
            }

        # Preserve a useful rejection explanation while deriving the exact
        # breakout/RR arithmetic from the same TBS references as the signal.
        close = float(candle.close)
        if tbs.direction == "long" and close > tbs.high:
            risk, reward = close - tbs.low, tbs.crt_high - close
        elif tbs.direction == "short" and close < tbs.low:
            risk, reward = tbs.high - close, close - tbs.crt_low
        else:
            continue
        if risk > 0 and reward > 0:
            rr = reward / risk
            if rr < min_rr and (low_rr is None or rr > low_rr["rr"]):
                low_rr = {"time": int(candle.time), "close": close, "rr": rr}

    if low_rr is not None:
        return {
            **base, "status": "rejected",
            "reason": "reward_risk_below_minimum",
            "best_confirmation_time": low_rr["time"],
            "best_confirmation_close": low_rr["close"],
            "best_rr": round(low_rr["rr"], 6),
        }
    return {
        **base, "status": "rejected",
        "reason": "no_qualifying_model1_confirmation",
        "best_confirmation_close": None, "best_rr": None,
    }

def fallback_model1_candidates(setup, tbs_frame, confirmation_frame, entry_stage,
                               min_rr=2.0, after_time=None):
    """Build 5M Model #1 candidates for an explicitly activated fallback stage.

    Pass the original 15M TBS rows for fallback 1, or fresh 5M TBS rows for
    fallback 2. The caller controls stage activation and the first eligible
    confirmation timestamp; this function never advances stages itself.
    """
    from strategy.tbs import model1_confirmation

    if entry_stage not in ("5m_fallback_1", "5m_fallback_2"):
        raise ValueError("Invalid 5M fallback stage")
    if tbs_frame.empty or confirmation_frame.empty:
        return []
    confirmations = confirmation_frame.sort_values("time").drop_duplicates("time")
    rows = tbs_frame.sort_values("time").drop_duplicates("time")
    for row in rows.itertuples(index=False):
        if not setup["active_from"] <= int(row.time) < setup["active_until"]:
            continue
        if (
            entry_stage == "5m_fallback_2"
            and after_time is not None
            and int(row.time) < int(after_time)
        ):
            continue
        tbs = detect_tbs(row, setup["direction"], setup["crt_high"], setup["crt_low"])
        if tbs is None:
            continue
        for confirm in confirmations.itertuples(index=False):
            confirm_time = int(confirm.time)
            if confirm_time <= tbs.time:
                continue
            if after_time is not None and confirm_time < int(after_time):
                continue
            if not setup["active_from"] <= confirm_time < setup["active_until"]:
                continue
            signal = model1_confirmation(tbs, confirm, min_rr=min_rr)
            if signal is None:
                continue
            return [{
                "signal_candidate_id": (
                    f'{setup["setup_id"]}:{entry_stage}:{tbs.time}:{signal.confirmation_time}'
                ),
                "setup_id": setup["setup_id"],
                "symbol": setup["symbol"],
                "source_timeframe": "5m",
                "direction": signal.direction,
                "tbs_time": tbs.time,
                "confirmation_time": signal.confirmation_time,
                "entry_reference": signal.entry,
                "stop_reference": signal.stop,
                "target_reference": signal.target,
                "risk_per_unit": signal.risk_per_unit,
                "reward_per_unit": signal.reward_per_unit,
                "rr": signal.rr,
                "status": "signal_candidate_only",
                "entry_stage": entry_stage,
                "rule_version": "provisional_close_beyond_tbs_extreme_v1",
            }]
    return []
