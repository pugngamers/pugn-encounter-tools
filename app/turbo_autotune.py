"""Bounded worker-count calibration; no emulator imports or RNG writes."""
from __future__ import annotations
import hashlib, json, math, platform, time
from pathlib import Path
import psutil
from turbo_common import ROOT, atomic_json, read_json

MAX_WORKERS = 35
MIB = 1024**2
CACHE_TTL = 7 * 86400


def hardware():
    logical = psutil.cpu_count() or 1
    try:
        logical = min(logical, len(psutil.Process().cpu_affinity()))
    except (AttributeError, OSError, psutil.Error):
        pass
    vm = psutil.virtual_memory()
    return {'logical': max(1, logical), 'physical': min(logical, psutil.cpu_count(logical=False) or logical),
            'ram': int(vm.total), 'available': int(vm.available), 'machine': platform.node(),
            'cpu': platform.processor() or platform.machine()}


def memory_cap(available, rss=220*MIB, running=0):
    # Conservative estimate before launching; later replaced by measured RSS.
    # Leave at least 1 GiB free. Already-running workers consume RAM too.
    return max(1, min(MAX_WORKERS, running + max(0, int((available-1024*MIB)//max(160*MIB,rss)))))


def candidates(hw, cap):
    logical = hw['logical']; physical=hw['physical']
    # Test actual throughput, including oversubscription. No assumption that
    # more processes or more CPU utilization mean more unique encounters.
    counts = [max(1,min(physical, math.ceil(logical/2))), physical, logical,
              math.ceil(logical*1.5), min(logical*2,cap)]
    return sorted(set(max(1,min(cap,n)) for n in counts))


def cache_key(hw, config):
    key={k:hw[k] for k in ('logical','physical','ram','machine','cpu')}
    key.update(mode=config['mode'],targets=config.get('targets'),rom=config.get('rom'),version=2)
    return hashlib.sha256(json.dumps(key,sort_keys=True).encode()).hexdigest()


class Tuner:
    """Increasing trial sizes, warm-up excluded; best measured size wins.

    A small preference for fewer processes avoids selecting a noisy near-tie.
    A cached result is used on later hunts on the same hardware/mode/targets.
    """
    def __init__(self, config, hw=None, cache_dir=None, clock=time.monotonic):
        self.hw=hw or hardware(); self.clock=clock
        self.cap=memory_cap(self.hw['available'])
        self.cache_dir=Path(cache_dir or ROOT/'shared_monitor_data'/'tuning')
        self.cache_path=self.cache_dir/(cache_key(self.hw,config)+'.json')
        self.samples=[]; self.trials=candidates(self.hw,self.cap); self.index=0
        self.warmup=12 if config['mode'] in ('Spin','Sweet Scent','Fishing') else 20
        self.duration=25 if config['mode'] in ('Spin','Sweet Scent','Fishing') else 45
        self.ready_at=None; self.baseline=None; self.sample_at=None
        self.recalibrated=False; self.monitor_at=None; self.monitor_baseline=None; self.low_windows=0
        self.target=self.trials[0]; self.done=False; self.cached=False; self.constrained=False
        self.recovery_fallback=None
        cached=read_json(self.cache_path) or {}
        if not isinstance(cached,dict): cached={}
        stamp=cached.get('time',0)
        if not config.get('retune') and type(cached.get('count')) is int and 1<=cached['count']<=self.cap and isinstance(stamp,(int,float)) and 0<=time.time()-stamp<CACHE_TTL:
            self.target=cached['count']; self.done=True; self.cached=True
            # A cached worker count also needs a baseline for later retuning.
            samples=cached.get('samples',[])
            if isinstance(samples,list):
                self.samples=[x for x in samples if isinstance(x,dict)
                    and type(x.get('count')) is int and 1<=x['count']<=MAX_WORKERS
                    and type(x.get('unique_per_min')) in (int,float)
                    and math.isfinite(x['unique_per_min']) and x['unique_per_min']>=0]

    def reset_window(self):
        self.ready_at=None; self.baseline=None; self.sample_at=None

    def restart_after_interruption(self, cap, running):
        """Discard stale samples/cache, trial around the live worker count.
        Preserve the current count if no useful encounters are measured."""
        self.cap=max(1,min(MAX_WORKERS,cap))
        current=max(1,min(self.cap,running))
        self.recovery_fallback=current
        self.trials=[current]+sorted(set(n for n in (max(1,current-2),min(self.cap,current+2)) if n!=current))
        self.index=0; self.target=current; self.samples=[]
        self.done=False; self.cached=False; self.constrained=False; self.recalibrated=False
        self.monitor_at=None; self.monitor_baseline=None; self.low_windows=0
        self.reset_window()
        return self.target

    def constrain(self, cap):
        cap=max(1,min(MAX_WORKERS,cap))
        if cap<self.target:
            self.target=cap
            self.constrained=True
            self.done=True # memory pressure overrides experimental counts
            self.reset_window()
        self.cap=min(self.cap,cap)
        return self.target

    def observe(self, running, healthy, unique):
        """Call after ingest. Only benchmark settled, healthy worker sets."""
        now=self.clock()
        if self.done:
            # One bounded retune if sustained throughput falls far below the
            # measured peak. Never chase noisy or zero-target samples.
            if self.recalibrated or self.constrained or not self.samples or running!=self.target or healthy!=self.target:
                self.monitor_at=None; self.low_windows=0
                return self.target
            if self.monitor_at is None:
                self.monitor_at=now; self.monitor_baseline=unique
                return self.target
            if now-self.monitor_at<60:return self.target
            rate=(unique-self.monitor_baseline)*60/(now-self.monitor_at)
            self.monitor_at=now;self.monitor_baseline=unique
            peak=max(s['unique_per_min'] for s in self.samples)
            self.low_windows=self.low_windows+1 if peak>=10 and rate<peak*.65 else 0
            if self.low_windows>=2:
                self.recalibrated=True;self.done=False;self.samples=[]
                self.trials=sorted(set(max(1,min(self.cap,n)) for n in (self.target-2,self.target,self.target+2)))
                self.index=0;self.target=self.trials[0];self.reset_window()
            return self.target
        if running!=self.target or healthy!=self.target:
            self.reset_window(); return self.target
        if self.ready_at is None:
            self.ready_at=now; return self.target
        if self.baseline is None:
            if now-self.ready_at>=self.warmup:
                self.baseline=unique; self.sample_at=now
            return self.target
        if now-self.sample_at<self.duration:return self.target
        # Sparse target selections need a longer sample, but never stall tuning
        # indefinitely if the chosen species is absent.
        if unique-self.baseline<5 and now-self.sample_at<3*self.duration:
            return self.target
        rate=(unique-self.baseline)*60/(now-self.sample_at)
        self.samples.append({'count':self.target,'unique_per_min':round(rate,2)})
        self.index+=1; self.reset_window()
        if self.index<len(self.trials) and self.trials[self.index]<=self.cap:
            self.target=self.trials[self.index]; return self.target
        self.done=True
        peak=max(s['unique_per_min'] for s in self.samples)
        # Select the smallest count within 5% of the measured peak.
        self.target=min(s['count'] for s in self.samples if s['unique_per_min']>=peak*.95) if peak>0 else min(self.cap,self.recovery_fallback or self.hw['physical'])
        self.target=min(self.target,self.cap)
        if peak>0:
            self.cache_dir.mkdir(parents=True,exist_ok=True)
            atomic_json(self.cache_path,{'count':self.target,'time':time.time(),'samples':self.samples,'hardware':self.hw})
        return self.target
