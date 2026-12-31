from strategy.entry_engine import EntryState

def test_same_15m_tbs_boundary_first_fallback():
    s=EntryState("s")
    s.record_15m_tbs(101,99)
    s.mark_15m_missed()
    assert s.fallback1_confirmed(102,"long")
    assert s.traded

def test_fresh_5m_setup_second_fallback():
    s=EntryState("s")
    s.record_15m_tbs(101,99)
    s.mark_15m_missed()
    s.fallback1_missed()
    assert s.fallback2_confirmed(104,102,105,"long")

def test_one_entry_only():
    s=EntryState("s")
    s.record_15m_tbs(101,99); s.mark_15m_missed()
    assert s.fallback1_confirmed(102,"long")
    assert not s.fallback2_confirmed(104,102,105,"long")
