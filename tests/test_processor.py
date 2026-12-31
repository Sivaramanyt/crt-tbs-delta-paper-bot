import pandas as pd

from strategy.processor import active_crt_setups, tbs_candidates


def frame(rows):
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])


def test_crt_activates_only_after_c2_closes_for_next_four_hour_window():
    candles = frame([
        [0, 10, 12, 8, 11, 1],
        [14_400, 9, 11, 7, 9, 1],
    ])
    assert active_crt_setups("XRPUSD", candles, 28_799) == []
    setups = active_crt_setups("XRPUSD", candles, 28_800)
    assert len(setups) == 1
    assert setups[0]["direction"] == "long"
    assert setups[0]["active_until"] == 43_200
    assert active_crt_setups("XRPUSD", candles, 43_200) == []


def test_tbs_candidate_must_be_inside_active_window():
    setup = {
        "setup_id": "XRPUSD:long:0:14400",
        "symbol": "XRPUSD",
        "direction": "long",
        "crt_high": 12,
        "crt_low": 8,
        "active_from": 28_800,
        "active_until": 43_200,
    }
    candles = frame([
        [28_500, 9, 10, 7, 9, 1],
        [28_800, 8.5, 9.5, 7.5, 8.8, 1],
        [29_100, 8.8, 10, 8.2, 9.5, 1],
    ])
    found = tbs_candidates(setup, candles, "15m")
    assert len(found) == 1
    assert found[0]["timeframe"] == "15m"
    assert found[0]["status"] == "candidate_only"


def test_invalid_timeframe_rejected():
    try:
        tbs_candidates({}, frame([]), "1m")
    except ValueError:
        pass
    else:
        raise AssertionError("unsupported timeframe must fail")
