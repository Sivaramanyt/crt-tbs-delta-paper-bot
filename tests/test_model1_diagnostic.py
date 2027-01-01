import pandas as pd

from strategy.processor import model1_candidates, model1_diagnostic


def frame(rows):
    return pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])


def test_model1_diagnostic_uses_same_confirmation_as_signal_candidate():
    setup = {
        "setup_id": "DOGEUSD:long:1:2",
        "symbol": "DOGEUSD",
        "direction": "long",
        "crt_high": 100,
        "crt_low": 90,
        "active_from": 100,
        "active_until": 10_000,
    }
    tbs = frame([[300, 90.5, 92, 89, 91, 1]])
    confirmation = frame([[600, 91, 93, 90.5, 92.5, 1]])

    candidates = model1_candidates(setup, tbs, confirmation)
    diagnostic = model1_diagnostic(setup, tbs, confirmation)

    assert len(candidates) == 1
    assert diagnostic["status"] == "qualified"
    assert diagnostic["best_confirmation_time"] == candidates[0]["confirmation_time"]
    assert diagnostic["best_confirmation_close"] == candidates[0]["entry_reference"]
    assert diagnostic["best_rr"] == round(candidates[0]["rr"], 6)


def test_model1_diagnostic_rejects_same_candle_as_signal_generator():
    setup = {
        "setup_id": "DOGEUSD:long:1:2",
        "symbol": "DOGEUSD",
        "direction": "long",
        "crt_high": 100,
        "crt_low": 90,
        "active_from": 100,
        "active_until": 10_000,
    }
    tbs = frame([[300, 90.5, 92, 89, 91, 1]])
    confirmation = frame([[600, 91, 92, 90.5, 91.8, 1]])

    assert model1_candidates(setup, tbs, confirmation) == []
    diagnostic = model1_diagnostic(setup, tbs, confirmation)
    assert diagnostic["status"] == "rejected"
    assert diagnostic["reason"] == "no_qualifying_model1_confirmation"
