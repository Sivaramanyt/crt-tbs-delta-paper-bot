"""Entry sequencing: 15M primary, same 15M TBS on 5M, fresh 5M TBS."""
from dataclasses import dataclass,field

@dataclass
class EntryState:
    setup_id:str
    stage:str="15m_primary"
    fifteen_tbs_high:float|None=None
    fifteen_tbs_low:float|None=None
    traded:bool=False
    events:list=field(default_factory=list)

    def record_15m_tbs(self,high,low):
        if self.traded or self.stage!="15m_primary": return
        self.fifteen_tbs_high=float(high); self.fifteen_tbs_low=float(low)
        self.events.append("15m_tbs_marked")

    def mark_15m_missed(self):
        if not self.traded and self.stage=="15m_primary":
            self.stage="5m_fallback_1"; self.events.append("15m_entry_missed")

    def fallback1_confirmed(self,close,direction):
        if self.traded or self.stage!="5m_fallback_1" or self.fifteen_tbs_high is None: return False
        hit=close>self.fifteen_tbs_high if direction=="long" else close<self.fifteen_tbs_low
        if hit:
            self.traded=True; self.stage="completed"; self.events.append("5m_fallback_1_entry")
        return hit

    def fallback1_missed(self):
        if not self.traded and self.stage=="5m_fallback_1":
            self.stage="5m_fallback_2"; self.events.append("5m_fallback_1_missed")

    def fallback2_confirmed(self,fresh_tbs_high,fresh_tbs_low,close,direction):
        if self.traded or self.stage!="5m_fallback_2": return False
        hit=close>fresh_tbs_high if direction=="long" else close<fresh_tbs_low
        if hit:
            self.traded=True; self.stage="completed"; self.events.append("5m_fallback_2_entry")
        return hit
