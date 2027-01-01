import pandas as pd

from strategy.entry_engine import EntryState
from strategy.tbs import detect_tbs


def candle(time, open_, high, low, close):
    return pd.Series({
        "time": time, "open": open_, "high": high, "low": low,
        "close": close, "volume": 1,
    })


def bullish_tbs(time=10):
    return detect_tbs(candle(time, 90.5, 92, 89, 91), "long", 100, 90)


def test_same_15m_tbs_boundary_first_fallback():
    state = EntryState("setup-1", "long")
    original = bullish_tbs()
    assert state.record_15m_tbs(original)
    state.mark_15m_missed()

    signal = state.fallback1_confirmed(candle(11, 91, 93, 90.5, 92.5))
    assert signal is not None
    assert signal.stop == original.low
    assert state.traded
    assert state.stage == "completed"


def test_fresh_5m_setup_second_fallback():
    state = EntryState("setup-2", "long")
    assert state.record_15m_tbs(bullish_tbs())
    state.mark_15m_missed()
    state.fallback1_missed()

    fresh = detect_tbs(candle(20, 90.5, 91, 89, 90.5), "long", 100, 90)
    signal = state.fallback2_confirmed(
        fresh, candle(21, 90.5, 92, 90, 91.5)
    )
    assert signal is not None
    assert state.traded
    assert state.events[-1] == "5m_fallback_2_entry"


def test_one_entry_only():
    state = EntryState("setup-3", "long")
    assert state.record_15m_tbs(bullish_tbs())
    state.mark_15m_missed()

    first = state.fallback1_confirmed(candle(11, 91, 93, 90.5, 92.5))
    assert first is not None
    assert state.fallback2_confirmed(
        bullish_tbs(20), candle(21, 91, 93, 90.5, 92.5)
    ) is None

def test_entry_state_round_trip_preserves_primary_tbs_and_progress():
    from strategy.entry_engine import EntryState

    original = EntryState("setup-roundtrip", "long")
    tbs = bullish_tbs(time=900)
    assert original.record_15m_tbs(tbs)
    restored = EntryState.from_document(original.to_document())

    assert restored.setup_id == original.setup_id
    assert restored.direction == "long"
    assert restored.stage == "15m_primary"
    assert restored.fifteen_tbs == tbs
    assert restored.events == ["15m_tbs_marked"]
    assert not restored.traded


def test_entry_state_round_trip_preserves_completed_signal():
    from strategy.entry_engine import EntryState

    original = EntryState("setup-completed", "long")
    assert original.record_15m_tbs(bullish_tbs())
    signal = original.primary_confirmed(candle(11, 91, 93, 90.5, 92.5))
    assert signal is not None

    restored = EntryState.from_document(original.to_document())
    assert restored.stage == "completed"
    assert restored.traded
    assert restored.signal == signal

def test_entry_state_accepts_only_one_primary_15m_tbs():
    state = EntryState("setup-one-tbs", "long")
    assert state.record_15m_tbs(bullish_tbs(time=10))
    assert not state.record_15m_tbs(bullish_tbs(time=20))
    assert state.fifteen_tbs.time == 10


def test_expired_entry_state_is_terminal_and_round_trips():
    state = EntryState("setup-expired", "long")
    assert state.record_15m_tbs(bullish_tbs())
    assert state.expire()
    assert state.stage == "expired"
    assert not state.traded
    assert not state.paper_filled()
    assert state.primary_confirmed(candle(11, 91, 93, 90.5, 92.5)) is None
    restored = EntryState.from_document(state.to_document())
    assert restored.stage == "expired"
    assert restored.events[-1] == "entry_window_expired"


def test_fallback1_missed_activates_fresh_fallback2_at_next_candle():
    state = EntryState("setup-fallback-order", "long")
    assert state.record_15m_tbs(bullish_tbs())
    state.mark_15m_missed(900)
    state.fallback1_missed(1200)
    assert state.stage == "5m_fallback_2"
    assert state.stage_activated_at == 1200
    assert state.fallback1_confirmed(candle(1200, 91, 93, 90.5, 92.5)) is None
