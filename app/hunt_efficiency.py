"""Pure helpers for natural hunting throughput. No game memory writes."""
from collections import deque
from dataclasses import dataclass

class Diversity:
    """Bounded recent PID window. Pay extra delay only when repeats appear."""
    def __init__(self,window=64):
        self.window=window
        self.recent=deque()
        self.counts={}
        self.repeats=deque(maxlen=window)
        self.external=0.0
    def record(self,pid):
        duplicate=pid in self.counts
        if len(self.recent)==self.window:
            old=self.recent.popleft()
            self.counts[old]-=1
            if not self.counts[old]:del self.counts[old]
        self.recent.append(pid)
        self.counts[pid]=self.counts.get(pid,0)+1
        self.repeats.append(int(duplicate))
    def delay_ceiling(self):
        ratio=sum(self.repeats)/len(self.repeats) if len(self.repeats)>=8 else 0
        ratio=max(ratio,self.external)
        if ratio>=.5:return 160
        if ratio>=.2:return 80
        if ratio>=.08:return 24
        return 4

def eligible_metric(total,eligible,targets):
    return eligible if targets else total  # perfect-only hunts also evaluate every PID

def method1_forecast(seed,tid,sid,*,calls=100000,limit=8):
    """Consecutive Method 1 RNG draws only; offsets are calls, NOT frames.
    No claims about encounter-specific call order or timing."""
    if not 0<=seed<=0xffffffff or not 0<=tid<=65535 or not 0<=sid<=65535:
        raise ValueError("Invalid RNG or trainer identity")
    if not 1<=calls<=100000 or not 1<=limit<=20:
        raise ValueError("Forecast bounds exceeded")
    def advance(x):return (x*0x41c64e6d+0x6073)&0xffffffff
    a=advance(seed);b=advance(a);c=advance(b);d=advance(c)
    result=[]
    for offset in range(calls):
        pid=(a>>16)|((b>>16)<<16)
        if ((pid>>16)^(pid&65535)^tid^sid)<8:
            iv1=(c>>16)&0x7fff;iv2=(d>>16)&0x7fff
            ivs=tuple((word>>shift)&31 for word in (iv1,iv2) for shift in (0,5,10))
            result.append((offset,pid,ivs))
            if len(result)>=limit:break
        a,b,c,d=b,c,d,advance(d)
    return result

def stable_non_target(records,expected_species=None):
    """Reject only a complete stable valid non-egg, non-shiny, non-perfect record."""
    if len(records)!=3:return None
    for p in records:
        if p is None or p.is_empty or not p.is_valid or p.is_egg:return None
        if expected_species is not None and p.species.name!=expected_species:return None
        if p.is_shiny or p.ivs.sum()==186:return None
    if any(p.data!=records[0].data for p in records[1:]):return None
    return records[-1]
