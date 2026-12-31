"""Paper-only trade validation and journal record construction."""
from datetime import datetime,timezone

def validate_trade(entry,stop,target,side,risk_usd):
    entry,stop,target=map(float,(entry,stop,target))
    if entry<=0 or risk_usd<=0: return False
    if side=="long" and not stop<entry<target: return False
    if side=="short" and not target<entry<stop: return False
    risk=abs(entry-stop)
    return risk>0 and abs(target-entry)/risk>=2.0

def make_trade(symbol,setup_id,side,entry,stop,target,quantity,risk_usd,timeframe,metadata=None):
    if not validate_trade(entry,stop,target,side,risk_usd):
        raise ValueError("Trade rejected: invalid geometry or reward/risk below 2R")
    return {"symbol":symbol,"setup_id":setup_id,"side":side,"entry":float(entry),
            "stop":float(stop),"target":float(target),"quantity":float(quantity),
            "risk_usd":float(risk_usd),"timeframe":timeframe,"status":"open",
            "metadata":metadata or {},"created_at":datetime.now(timezone.utc).isoformat()}
