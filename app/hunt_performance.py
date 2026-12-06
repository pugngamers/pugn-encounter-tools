"""Compact exact telemetry and native struct-based Gen III record decoding."""
from array import array
from bisect import bisect_left
import math
import struct

_HEADER=struct.Struct("<2I")
_WORDS=struct.Struct("<12I")

def decode_record(raw,orders):
    pid,ot=_HEADER.unpack_from(raw)
    k=pid^ot
    w=_WORDS.unpack_from(raw,32)
    a,b,c,d=(i*3 for i in orders[pid%24])
    return raw[:32]+_WORDS.pack(w[a]^k,w[a+1]^k,w[a+2]^k,w[b]^k,w[b+1]^k,w[b+2]^k,w[c]^k,w[c+1]^k,w[c+2]^k,w[d]^k,w[d+1]^k,w[d+2]^k)+raw[80:100]

class ExactPIDSet:
    """Use a normal set initially, then compact sorted uint32 shards.
    No probabilistic false positives; used ONLY for telemetry, never filtering targets."""
    def __init__(self,threshold=32768):
        self._small=set()
        self._shards={}
        self._count=0
        self.threshold=threshold
    def __len__(self):return self._count
    def __contains__(self,pid):
        if self._small is not None:return pid in self._small
        a=self._shards.get(pid>>20)
        if a is None:return False
        i=bisect_left(a,pid)
        return i<len(a) and a[i]==pid
    def add(self,pid):
        if type(pid) is not int or not 0<=pid<=0xffffffff:raise ValueError("Invalid PID")
        if self._small is not None:
            n=len(self._small)
            self._small.add(pid)
            if len(self._small)==n:return False
            self._count+=1
            if self._count>=self.threshold:
                for value in sorted(self._small):
                    self._shards.setdefault(value>>20,array("I")).append(value)
                self._small=None
            return True
        key=pid>>20
        a=self._shards.get(key)
        if a is None:
            self._shards[key]=array("I",[pid])
        else:
            i=bisect_left(a,pid)
            if i<len(a) and a[i]==pid:return False
            a.insert(i,pid)
        self._count+=1
        return True

def cpu_temperature(psutil):
    """Return only recognized CPU sensors; unsupported platforms are unknown."""
    try:
        groups=psutil.sensors_temperatures()
    except (AttributeError,NotImplementedError,OSError):
        return None
    readings=[]
    for name,sensors in groups.items():
        if name.lower() not in ("coretemp","k10temp","zenpower","cpu_thermal","x86_pkg_temp"):continue
        for sensor in sensors:
            value=sensor.current
            if isinstance(value,(float,int)) and math.isfinite(value) and 0<value<125:
                readings.append(value)
    return max(readings,default=None)

class ThermalGuard:
    """Only shrink after three sustained hot samples; no forced process kill."""
    def __init__(self):
        self.hot=0
        self.last_action=None
    def observe(self,temp,running,now):
        self.hot=self.hot+1 if temp is not None and temp>=95 else 0
        if self.hot>=3 and running>1 and (self.last_action is None or now-self.last_action>=60):
            self.last_action=now
            self.hot=0
            return max(1,running-max(1,running//4))
        return None

def method_share(slots,species):
    """Base encounter-table share, not encounters/minute or modified odds."""
    total=sum(s.encounter_rate for s in slots)
    return sum(s.encounter_rate for s in slots if s.species.name.casefold()==species.casefold())/total if total else 0.0


class HuntRecovery:
    """Detect supervisor suspension or persistent FPS loss, not screen state.
    All timestamps are injected for deterministic tests. No power-plan changes."""
    def __init__(self):
        self.last_mono=None
        self.last_wall=None
        self.last_recovery=None
        self.workers=None
        self.baseline=[]
        self.low=0

    def reset_fps(self):
        self.workers=None
        self.baseline=[]
        self.low=0

    def gap(self, now, wall):
        # Some platforms exclude suspend from monotonic time; use both clocks.
        resumed=self.last_mono is not None and (
            now-self.last_mono>=15 or wall-self.last_wall>=15)
        self.last_mono,self.last_wall=now,wall
        if resumed:
            self.reset_fps()
        return resumed

    def fps_drop(self, now, statuses, settled):
        # Only compare complete, fresh samples from the same worker set.
        if not settled or not statuses:
            self.reset_fps()
            return False
        names=tuple(sorted(statuses))
        values=[statuses[n].get('fps') for n in names]
        if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in values):
            self.low=0
            return False
        if names!=self.workers:
            self.reset_fps()
            self.workers=names
        rate=sum(values)
        if len(self.baseline)<3:
            self.baseline.append(rate)
            return False
        reference=sorted(self.baseline)[1]
        if rate<reference*.65:
            self.low+=1
        else:
            self.low=0
            # Track improvements and normal variance, never train on a slowdown.
            self.baseline=(self.baseline+[rate])[-3:]
        return self.low>=3 and (self.last_recovery is None or now-self.last_recovery>=180)

    def recovered(self, now):
        self.last_recovery=now
        self.reset_fps()
