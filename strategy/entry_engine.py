"""One-entry-per-CRT state machine: 15M, then two ordered 5M fallbacks."""
from dataclasses import asdict, dataclass, field
from strategy.tbs import Model1Signal, TBSSetup, model1_confirmation


@dataclass
class EntryState:
    setup_id: str
    direction: str = "long"
    stage: str = "15m_primary"
    stage_activated_at: int | None = None
    fifteen_tbs: TBSSetup | None = None
    traded: bool = False
    events: list = field(default_factory=list)
    signal: Model1Signal | None = None

    def __post_init__(self):
        if self.direction not in ("long", "short"):
            raise ValueError("direction must be 'long' or 'short'")
        if self.stage not in ("15m_primary", "5m_fallback_1", "5m_fallback_2", "completed", "expired"):
            raise ValueError("invalid entry stage")
        if self.traded and self.stage != "completed":
            raise ValueError("traded state must be completed")

    def to_document(self):
        return {
            "setup_id": self.setup_id,
            "direction": self.direction,
            "stage": self.stage,
            "stage_activated_at": self.stage_activated_at,
            "fifteen_tbs": asdict(self.fifteen_tbs) if self.fifteen_tbs else None,
            "traded": self.traded,
            "events": list(self.events),
            "signal": asdict(self.signal) if self.signal else None,
        }

    @classmethod
    def from_document(cls, document):
        tbs = document.get("fifteen_tbs")
        signal = document.get("signal")
        return cls(
            setup_id=document["setup_id"],
            direction=document["direction"],
            stage=document.get("stage", "15m_primary"),
            stage_activated_at=document.get("stage_activated_at"),
            fifteen_tbs=TBSSetup(**tbs) if tbs else None,
            traded=bool(document.get("traded", False)),
            events=list(document.get("events", [])),
            signal=Model1Signal(**signal) if signal else None,
        )

    def _finish(self, signal, event):
        if self.traded or self.stage == "expired" or signal is None:
            return None
        self.signal = signal
        self.traded = True
        self.stage = "completed"
        self.events.append(event)
        return signal

    def record_15m_tbs(self, tbs):
        if self.traded or self.stage != "15m_primary" or self.fifteen_tbs is not None:
            return False
        if tbs.direction != self.direction:
            return False
        self.fifteen_tbs = tbs
        self.events.append("15m_tbs_marked")
        return True

    def primary_confirmed(self, confirmation_candle, crt_valid=True, min_rr=2.0):
        if self.traded or self.stage != "15m_primary" or not crt_valid or self.fifteen_tbs is None:
            return None
        signal = model1_confirmation(self.fifteen_tbs, confirmation_candle, min_rr)
        return self._finish(signal, "15m_model1_entry")

    def mark_15m_missed(self, activated_at=None):
        if not self.traded and self.stage == "15m_primary":
            self.stage = "5m_fallback_1"
            self.stage_activated_at = int(activated_at) if activated_at is not None else None
            self.events.append("15m_entry_missed")

    def fallback1_confirmed(self, confirmation_candle, crt_valid=True, min_rr=2.0):
        """5M breakout/confirmation reusing the exact 15M TBS candle levels."""
        if self.traded or self.stage != "5m_fallback_1" or not crt_valid or self.fifteen_tbs is None:
            return None
        signal = model1_confirmation(self.fifteen_tbs, confirmation_candle, min_rr)
        return self._finish(signal, "5m_fallback_1_entry")

    def fallback1_missed(self, activated_at=None):
        if not self.traded and self.stage == "5m_fallback_1":
            self.stage = "5m_fallback_2"
            self.stage_activated_at = int(activated_at) if activated_at is not None else None
            self.events.append("5m_fallback_1_missed")

    def fallback2_confirmed(self, fresh_tbs, confirmation_candle, crt_valid=True, min_rr=2.0):
        """Use a fresh 5M TBS only after Option 1 was missed."""
        if self.traded or self.stage != "5m_fallback_2" or not crt_valid:
            return None
        if fresh_tbs.direction != self.direction:
            return None
        signal = model1_confirmation(fresh_tbs, confirmation_candle, min_rr)
        return self._finish(signal, "5m_fallback_2_entry")

    def paper_filled(self):
        """Lock the CRT setup after any stage's simulated order fills."""
        if self.traded or self.stage in ("completed", "expired"):
            return False
        self.traded = True
        self.stage = "completed"
        self.events.append("paper_entry_filled")
        return True

    def expire(self):
        """Close an unfinished entry lifecycle when its 4H CRT window ends."""
        if self.traded or self.stage in ("completed", "expired"):
            return False
        self.stage = "expired"
        self.events.append("entry_window_expired")
        return True
