import pandas as pd
from strategy.tbs import detect_tbs
from strategy.entry_engine import EntryState


def c(t, o, h, l, cl):
    return pd.Series({"time": t, "open": o, "high": h, "low": l,
                      "close": cl, "volume": 1})


def make_tbs(t=10):
    return detect_tbs(c(t, 90.5, 92, 89, 91), "long", 100, 90)


def test_primary_15m_entry_completes_setup_once():
    state = EntryState("XRPUSD:crt:1", "long")
    assert state.record_15m_tbs(make_tbs())
    signal = state.primary_confirmed(c(11, 91, 93, 90.5, 92.5))
    assert signal is not None
    assert state.traded and state.stage == "completed"
    assert state.primary_confirmed(c(12, 92, 94, 91, 93)) is None


def test_fallback1_reuses_same_15m_tbs():
    state = EntryState("XRPUSD:crt:1", "long")
    original = make_tbs()
    state.record_15m_tbs(original)
    state.mark_15m_missed()
    signal = state.fallback1_confirmed(c(11, 91, 93, 90.5, 92.5))
    assert signal is not None and signal.stop == original.low
    assert state.stage == "completed"


def test_fallback2_requires_option1_missed_and_fresh_tbs():
    state = EntryState("XRPUSD:crt:1", "long")
    state.record_15m_tbs(make_tbs())
    state.mark_15m_missed()
    state.fallback1_missed()
    fresh = detect_tbs(c(20, 90.5, 91, 89, 90.5), "long", 100, 90)
    signal = state.fallback2_confirmed(fresh, c(21, 90.5, 92, 90, 91.5))
    assert signal is not None
    assert state.events[-1] == "5m_fallback_2_entry"


def test_no_entry_after_crt_invalid_or_wrong_stage():
    state = EntryState("XRPUSD:crt:1", "long")
    state.record_15m_tbs(make_tbs())
    assert state.primary_confirmed(c(11, 91, 93, 90.5, 92.5), crt_valid=False) is None
    state.mark_15m_missed()
    assert state.fallback2_confirmed(make_tbs(20), c(21, 91, 93, 90.5, 92.5)) is None


def test_fallback_activation_timestamp_persists_and_paper_fill_locks_setup():
    state = EntryState("XRPUSD:crt:2", "long")
    state.record_15m_tbs(make_tbs())
    state.mark_15m_missed(1200)
    restored = EntryState.from_document(state.to_document())
    assert restored.stage == "5m_fallback_1"
    assert restored.stage_activated_at == 1200
    assert restored.paper_filled()
    assert restored.stage == "completed"
    assert restored.traded
    assert not restored.paper_filled()


def test_fallback2_activation_timestamp_persists():
    state = EntryState("XRPUSD:crt:3", "long")
    state.record_15m_tbs(make_tbs())
    state.mark_15m_missed(1200)
    state.fallback1_missed(1500)
    restored = EntryState.from_document(state.to_document())
    assert restored.stage == "5m_fallback_2"
    assert restored.stage_activated_at == 1500


def test_expired_state_cannot_be_reopened_by_any_entry_stage():
    state = EntryState("XRPUSD:crt:expired", "long")
    state.record_15m_tbs(make_tbs())
    state.expire()
    assert state.primary_confirmed(c(11, 91, 93, 90.5, 92.5)) is None
    assert state.fallback1_confirmed(c(11, 91, 93, 90.5, 92.5)) is None
    assert state.fallback2_confirmed(make_tbs(20), c(21, 90.5, 92, 90, 91.5)) is None
