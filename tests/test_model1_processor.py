import pandas as pd

from strategy.processor import model1_candidates


def frame(rows):
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])


def setup():
    return {
        "setup_id": "XRPUSD:long:0:14400",
        "symbol": "XRPUSD",
        "direction": "long",
        "crt_high": 100,
        "crt_low": 90,
        "active_from": 28_800,
        "active_until": 43_200,
    }


def test_primary_model1_signal_is_candidate_only_and_uses_first_confirmation():
    candles = frame([
        [28_800, 90.5, 92, 89, 91, 1],
        [29_700, 91, 94, 90.5, 92.5, 1],
        [30_600, 93, 95, 92, 94, 1],
    ])
    found = model1_candidates(setup(), candles, candles)
    assert len(found) == 1
    assert found[0]["tbs_time"] == 28_800
    assert found[0]["confirmation_time"] == 29_700
    assert found[0]["status"] == "signal_candidate_only"
    assert found[0]["rr"] >= 2
    assert found[0]["rule_version"] == "provisional_close_beyond_tbs_extreme_v1"


def test_model1_candidate_rejects_confirmation_outside_crt_window():
    candles = frame([
        [28_800, 90.5, 92, 89, 91, 1],
        [43_200, 91, 94, 90.5, 93, 1],
    ])
    assert model1_candidates(setup(), candles, candles) == []


def test_model1_candidates_only_allow_15m_primary():
    try:
        model1_candidates(setup(), frame([]), frame([]), timeframe="5m")
    except ValueError:
        pass
    else:
        raise AssertionError("5m fallback is not enabled in this phase")

def test_model1_candidate_rejects_tbs_outside_active_window():
    candles = frame([
        [28_500, 90.5, 92, 89, 91, 1],
        [29_700, 91, 94, 90.5, 92.5, 1],
    ])
    assert model1_candidates(setup(), candles, candles) == []

def test_only_earliest_valid_primary_signal_is_returned_for_one_crt():
    candles = frame([
        [28_800, 90.5, 92, 89, 91, 1],
        [29_700, 91, 94, 90.5, 92.5, 1],
        [30_600, 90.5, 93, 88, 91, 1],
        [31_500, 91, 95, 90, 94, 1],
    ])
    found = model1_candidates(setup(), candles, candles)
    assert len(found) == 1
    assert found[0]["tbs_time"] == 28_800
    assert found[0]["confirmation_time"] == 29_700
    assert found[0]["entry_stage"] == "15m_primary"


def test_model1_diagnostic_reports_low_reward_risk():
    from strategy.processor import model1_diagnostic
    setup_data = {
        "setup_id": "XAUTUSD:short:1", "symbol": "XAUTUSD",
        "direction": "short", "crt_high": 3572.63, "crt_low": 3543.23,
        "active_from": 100, "active_until": 10000,
    }
    candles = frame([
        [100, 3568, 3572.63, 3562.91, 3566.36, 1],
        [1000, 3564, 3567, 3560, 3562.5, 1],
    ])
    result = model1_diagnostic(setup_data, candles.iloc[:1], candles)
    assert result["status"] == "rejected"
    assert result["reason"] == "reward_risk_below_minimum"
    assert result["five_minute_fallback_status"] == "not_enabled"


def test_model1_diagnostic_waits_without_later_closed_candle():
    from strategy.processor import model1_diagnostic
    setup_data = {
        "setup_id": "XAUTUSD:short:1", "symbol": "XAUTUSD",
        "direction": "short", "crt_high": 3572.63, "crt_low": 3543.23,
        "active_from": 100, "active_until": 10000,
    }
    candles = frame([[100, 3568, 3572.63, 3562.91, 3566.36, 1]])
    result = model1_diagnostic(setup_data, candles, candles)
    assert result["status"] == "waiting"
    assert result["reason"] == "no_later_closed_15m_candle"
