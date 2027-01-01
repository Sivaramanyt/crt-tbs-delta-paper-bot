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

from strategy.processor import candles_after_checkpoint


def test_strategy_cursor_returns_only_new_contiguous_candles():
    candles = frame([
        [900, 1, 2, 0, 1, 1],
        [1800, 1, 2, 0, 1, 1],
        [2700, 1, 2, 0, 1, 1],
        [3600, 1, 2, 0, 1, 1],
    ])
    new = candles_after_checkpoint(candles, "15m", 900, 5000, 1800)
    assert list(new.time) == [2700, 3600]


def test_strategy_cursor_stops_at_first_missing_candle():
    candles = frame([
        [900, 1, 2, 0, 1, 1],
        [2700, 1, 2, 0, 1, 1],
        [3600, 1, 2, 0, 1, 1],
    ])
    new = candles_after_checkpoint(candles, "15m", 900, 5000)
    assert list(new.time) == [900]


def test_strategy_cursor_supports_5m_and_rejects_invalid_timeframe():
    candles = frame([
        [900, 1, 2, 0, 1, 1],
        [1200, 1, 2, 0, 1, 1],
        [1500, 1, 2, 0, 1, 1],
    ])
    new = candles_after_checkpoint(candles, "5m", 900, 3000)
    assert list(new.time) == [900, 1200, 1500]


from strategy.processor import fallback_model1_candidates


def test_fallback1_uses_original_15m_tbs_with_5m_confirmation():
    setup = {
        "setup_id": "XRPUSD:crt:1", "symbol": "XRPUSD", "direction": "long",
        "crt_high": 110, "crt_low": 90, "active_from": 100, "active_until": 10000,
    }
    original_tbs = frame([[300, 92, 95, 89, 93, 1]])
    five_minute = frame([[600, 93, 97, 92, 96, 1]])
    found = fallback_model1_candidates(
        setup, original_tbs, five_minute, "5m_fallback_1", min_rr=2.0
    )
    assert len(found) == 1
    assert found[0]["source_timeframe"] == "5m"
    assert found[0]["entry_stage"] == "5m_fallback_1"
    assert found[0]["stop_reference"] == 89


def test_fallback_candidate_respects_activation_time():
    setup = {
        "setup_id": "XRPUSD:crt:1", "symbol": "XRPUSD", "direction": "long",
        "crt_high": 110, "crt_low": 90, "active_from": 100, "active_until": 10000,
    }
    original_tbs = frame([[300, 92, 95, 89, 93, 1]])
    five_minute = frame([
        [600, 93, 97, 92, 96, 1],
        [900, 93, 98, 92, 96, 1],
    ])
    found = fallback_model1_candidates(
        setup, original_tbs, five_minute, "5m_fallback_1",
        min_rr=2.0, after_time=900
    )
    assert len(found) == 1
    assert found[0]["confirmation_time"] == 900


def test_fallback2_requires_a_fresh_5m_tbs_after_activation():
    setup = {
        "setup_id": "XRPUSD:crt:2", "symbol": "XRPUSD", "direction": "long",
        "crt_high": 110, "crt_low": 90, "active_from": 100, "active_until": 10000,
    }
    five_minute = frame([
        [600, 92, 95, 89, 93, 1],
        [900, 93, 96, 92, 94, 1],
        [1200, 92, 95, 88, 93, 1],
        [1500, 93, 97, 92, 96, 1],
    ])
    found = fallback_model1_candidates(
        setup, five_minute, five_minute, "5m_fallback_2",
        min_rr=2.0, after_time=1200
    )
    assert len(found) == 1
    assert found[0]["tbs_time"] == 1200
    assert found[0]["confirmation_time"] == 1500
