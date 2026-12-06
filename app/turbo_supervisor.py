"""Hidden batch supervisor, incremental counters and adaptive background workers."""
from __future__ import annotations
import os, sys, time, shutil, subprocess, collections
from pathlib import Path
import psutil
from turbo_common import ROOT, ENV, EVENT, FILES, atomic_json, read_json, safe_profile, ProfileLock, digest, backup_and_promote, verify_collection, validate_state, hunt_seconds
from starter_batch_coordinator import BATCH_ENV, read_winner, claim_winner
from turbo_autotune import Tuner, memory_cap, MIB
from hunt_efficiency import eligible_metric
from hunt_performance import ExactPIDSet,ThermalGuard,cpu_temperature,HuntRecovery
from turbo_progress import Progress
from verified_pk3 import publish_verified_export


def launch_process(name, mode, env, logfile, headless=True):
    args=[sys.executable,str(ROOT/'pokebot.py'),name,'-m',mode,'-s','0' if headless else '1']
    if headless: args+=['-hl','-nv','-na']
    with logfile.open('ab') as f:
        return subprocess.Popen(args,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,
                  stdin=subprocess.DEVNULL, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))


def wait_parent(c, view=None):
    deadline=time.monotonic()+45
    while time.monotonic()<deadline:
        if view: view.pump()
        try:
            p=psutil.Process(c['parent'])
            if abs(p.create_time()-c['parent_created'])>0.01 or not p.is_running(): return
        except psutil.NoSuchProcess: return
        time.sleep(.15)
    raise RuntimeError('Original PokéBot did not close; no workers started.')


class Counters:
    def __init__(self):
        self.offsets={}; self.pids=ExactPIDSet(); self.target_pids=ExactPIDSet(); self.total=0; self.selected=0; self.shiny=0; self.perfect=0
        self.by_worker=collections.Counter(); self.history=collections.deque()
        self.duplicate_windows={}
    def ingest(self,path):
        try:
            with path.open('rb') as f:
                f.seek(self.offsets.get(path,0)); data=f.read()
        except OSError:
            return
        length=len(data)//EVENT.size*EVENT.size
        self.offsets[path]=self.offsets.get(path,0)+length
        for pid,species,flags in EVENT.iter_unpack(data[:length]):
            self.total+=1; self.by_worker[path.stem]+=1
            window=self.duplicate_windows.setdefault(path.stem,collections.deque(maxlen=64))
            window.append(int(not self.pids.add(pid)))
            if flags&8: self.target_pids.add(pid)
            self.shiny+=bool(flags&1); self.perfect+=bool(flags&2); self.selected+=bool(flags&4)
    def rate(self,targets=None):
        t=time.monotonic(); unique=eligible_metric(len(self.pids),len(self.target_pids),targets)
        self.history.append((t,unique))
        while len(self.history)>1 and self.history[1][0]<=t-60:self.history.popleft()
        dt=t-self.history[0][0]
        return round((unique-self.history[0][1])*60/dt) if dt>=2 else 0


def main(folder, view=None):
    folder=Path(folder).resolve(); c=read_json(folder/'config.json')
    if not c or folder != ROOT/'shared_monitor_data'/'turbo'/c['batch']: raise ValueError('Invalid batch folder')
    batch=c['batch']; source=safe_profile(c['source']); count=c['count']
    if not 1<=count<=35: raise ValueError('Invalid count')
    wait_parent(c, view)
    base_env=os.environ.copy(); base_env[ENV]=batch; base_env[BATCH_ENV]=batch
    base_env['PYTHONUTF8']='1'; base_env['PYTHONIOENCODING']='utf-8:replace'; base_env['POKEBOT_QUIET_START']='1'
    mode=c['mode']; base_env['POKEBOT_WILD_BATCH_CHILD']='1' if mode in ('Spin','Sweet Scent','Fishing') else '0'
    if mode=='Starters': base_env['POKEBOT_STARTER_BATCH_CHILD']='1'; base_env['POKEBOT_STARTER_CHOICE']=c['starter']
    if mode.startswith('Static'): base_env['POKEBOT_STATIC_BATCH_CHILD']='1'
    procs={}; names=[]; result='No Pokémon was promoted.'; reopen=True
    lock=ProfileLock(source)
    try:
        if any(digest(source/n)!=c['expected'][n] for n in FILES): raise RuntimeError('Main profile changed before workers launched')
        tuner=Tuner(c) if c.get('auto_tune') else None
        desired=tuner.target if tuner else count
        retired=set(); next_id=0; last_change=time.monotonic(); last=0; stopped=False
        counters=Counters(); failed=set(); tuning_aborted=False
        thermal=ThermalGuard(); temperature=None; thermal_cap=None
        next_diagnostics=0; diagnostics={}
        recovery=HuntRecovery(); recovery.gap(time.monotonic(),time.time())
        recovery_pending=None; recovery_reason=None; recovery_count=0; recovery_ready=0
        def pump():
            if view: view.pump()
        def grow(target):
            nonlocal next_id,last_change
            active=sum(p.poll() is None and n not in retired for n,p in procs.items())
            # Initial launches can exit very quickly (including valid rare finds).
            # Never retry indefinitely: this is a bounded number of attempts.
            for _ in range(max(0,target-active)):
                pump()
                if (folder/'stop').exists() or read_winner(batch) or any(folder.glob('*.rare.json')): break
                next_id+=1
                name=f'_T{batch[:12]}{next_id:03d}'; dest=ROOT/'profiles'/name
                dest.mkdir(exist_ok=False); names.append(name)
                for p in source.glob('*.yml'): shutil.copy2(p,dest/p.name)
                shutil.copy2(folder/'baseline.sav',dest/FILES[0]); shutil.copy2(folder/'baseline.ss1',dest/FILES[1])
                atomic_json(folder/'workers.json',names)
                if (folder/'stop').exists() or read_winner(batch) or any(folder.glob('*.rare.json')):
                    shutil.rmtree(dest); names.remove(name); atomic_json(folder/'workers.json',names); break
                procs[name]=launch_process(name,mode,base_env,folder/(name+'.log'))
                time.sleep(.08)
            last_change=time.monotonic()
        def shrink(target):
            nonlocal last_change
            active=[n for n,p in procs.items() if p.poll() is None and n not in retired]
            for n in reversed(active[target:]):
                # Only this worker retires; its tick never discards an already
                # recorded rare encounter, even if the marker races with it.
                (folder/(n+'.retire')).touch(); retired.add(n)
            last_change=time.monotonic()
        grow(desired)
        while True:
            try:
                pump()
                running=[n for n,p in procs.items() if p.poll() is None]
                winner=read_winner(batch)
                now=time.monotonic()
                wall=time.time()
                if recovery.gap(now,wall):
                    counters.history.clear()
                    next_diagnostics=0
                    thermal.hot=0
                    if tuner:
                        recovery_pending='system wake or interruption'
                        recovery_ready=now+10
                        tuner.reset_window(); tuner.monitor_at=None; tuner.low_windows=0
                        last_change=now
                if winner is None and (now-last>=1 or not running):
                    for marker in folder.glob('*.rare.json'):
                        rare=read_json(marker)
                        if rare:
                            claim_winner(batch,rare); winner=read_winner(batch)
                            if winner is None: (folder/'stop').touch()
                            break
                if now-last>=1 or not running:
                    for n in names: counters.ingest(folder/(n+'.bin'))
                    last=now
                    # Per-worker cross-instance duplicate feedback. Bound the
                    # update rate; no worker RNG writes or shared DB per wild encounter.
                    if int(now)//10!=int(now-1)//10:
                        for n in running:
                            window=counters.duplicate_windows.get(n,())
                            ratio=sum(window)/len(window) if len(window)>=8 else 0.0
                            atomic_json(folder/(n+'.diversity.json'),{'ratio':ratio},durable=False)
                    statuses={n:read_json(folder/(n+'.status.json')) or {} for n in procs}
                    # No endless retries if a worker errors or exits unexpectedly.
                    new_failed={n for n,p in procs.items() if p.poll() is not None and n not in retired and statuses[n].get('state') not in ('stopped','caught and saved','manual recovery required','battle ended without capture')}
                    if new_failed-failed:
                        print('Worker failures: '+', '.join(sorted(new_failed-failed)),flush=True); failed|=new_failed
                    stopping=(folder/'stop').exists()
                    rare_pending=winner is not None or any(folder.glob('*.rare.json'))
                    if now>=next_diagnostics:
                        next_diagnostics=now+10
                        settled=bool(tuner and tuner.done and not stopping and not rare_pending and not failed and not recovery_pending and len(running)==desired and not any(n in retired for n in running) and all(statuses[n].get('state')=='hunting' and 0<=wall-statuses[n].get('time',0)<15 for n in running))
                        if recovery.fps_drop(now,{n:statuses[n] for n in running},settled):
                            recovery_pending='sustained FPS drop'
                            recovery_ready=now+10
                            counters.history.clear()
                        temperature=cpu_temperature(psutil)
                        if tuner and not stopping and not rare_pending:
                            requested=thermal.observe(temperature,len(running),now)
                            if requested is not None:
                                thermal_cap=requested if thermal_cap is None else min(thermal_cap,requested)
                        diagnostics={'temperature_c':temperature,'thermal_cap':thermal_cap,'workers':{}}
                        for n in running:
                            st=statuses[n]
                            diagnostics['workers'][n]={k:st.get(k) for k in ('fps','encounters_per_min','cpu_percent','count','time')}
                        atomic_json(folder/'performance.json',diagnostics,durable=False)
                    if tuner and not stopping and not rare_pending and running:
                        healthy=sum(statuses[n].get('state')=='hunting' and time.time()-statuses[n].get('time',0)<15 for n in running)
                        # Check memory headroom before increasing the worker count.
                        rss=[]
                        for n in running:
                            try: rss.append(psutil.Process(procs[n].pid).memory_info().rss)
                            except (psutil.Error,AttributeError,OSError): pass
                        estimate=max(160*MIB, sum(rss)//len(rss)) if rss else 220*MIB
                        free=psutil.virtual_memory().available
                        cap=memory_cap(free,estimate,len(running))
                        if free<512*MIB and len(running)>1:
                            cap=min(cap,max(1,len(running)-max(1,(1024*MIB-free+estimate-1)//estimate)))
                        if thermal_cap is not None:cap=min(cap,thermal_cap)
                        previous=desired
                        retiring=any(n in retired for n in running)
                        if recovery_pending and not failed and healthy==len(running) and not retiring and now>=recovery_ready:
                            recovery_reason=recovery_pending; recovery_pending=None; recovery_count+=1
                            recovery.recovered(now)
                            tuner.restart_after_interruption(cap,len(running))
                            last_change=now; tuning_aborted=False
                            print(f'Re-optimizing workers: {recovery_reason}',flush=True)
                        tuner.constrain(cap)
                        if failed or (not tuner.done and now-last_change>100 and healthy!=len(running)):
                            tuning_aborted=True; tuner.done=True; tuner.target=min(tuner.target,len(running))
                        if recovery_pending and (failed or now-recovery_ready>100):
                            recovery_pending=None
                        if recovery_pending or retiring:
                            tuner.reset_window(); tuner.monitor_at=None; tuner.low_windows=0
                            desired=tuner.target
                        else:
                            desired=tuner.observe(len(running),healthy,eligible_metric(len(counters.pids),len(counters.target_pids),c.get('targets')))
                        # Keep existing workers during wake grace, unless memory/thermal cap requires retirement.
                        if not retiring and len(running)>desired and (not recovery_pending or desired<=cap<len(running)):
                            shrink(desired)
                        elif not retiring and not recovery_pending and not failed and len(running)<desired:
                            grow(desired)
                        if previous!=desired:
                            print(f'Worker count {previous} -> {desired}; samples: {tuner.samples}',flush=True)
                    label=('Rare found — catching and saving…' if rare_pending else 'Stopping safely…' if stopping else
                           'Recovering performance after interruption…' if recovery_pending else
                           'Re-optimizing workers after '+recovery_reason+'…' if tuner and not tuner.done and recovery_reason else
                           'Optimizing for your hardware…' if tuner and not tuner.done else 'Worker errors — hunting continues' if failed else 'Hunting in background')
                    rate=counters.rate(c.get('targets'))
                    duplicates=max(0,counters.total-len(counters.pids))
                    if view:
                        view.update(hunt_seconds(c),counters.total,len(counters.pids),label,
                                    rate=rate,eligible=eligible_metric(len(counters.pids),len(counters.target_pids),c.get('targets')),
                                    duplicates=duplicates,workers=len(running),diagnostics=diagnostics)
                    # Keep a compact recoverable summary instead of a scrolling console.
                    atomic_json(folder/'progress.json',{'elapsed':max(0,int(hunt_seconds(c))),'total':counters.total,
                                'unique_pids':len(counters.pids),'unique_target_pids':len(counters.target_pids),'duplicate_attempts':duplicates,'eligible_per_min':rate,'running':len(running),'target_workers':desired,
                                'status':label,'temperature_c':temperature,'thermal_cap':thermal_cap,'recovery_count':recovery_count,'recovery_reason':recovery_reason},durable=False)
                if not running: break
                time.sleep(.2)
            except KeyboardInterrupt:
                if not stopped: (folder/'stop').touch(); stopped=True
        if tuner:
            atomic_json(folder/'tuning.json',{'samples':tuner.samples,'selected':desired,'complete':tuner.done,
                       'cached':tuner.cached,'aborted':tuning_aborted,'memory_limited':tuner.constrained,'hardware':tuner.hw})
        if not read_winner(batch) and failed:
            result='Hunt ended without a verified capture; worker errors retained in '+str(folder)
        winner=read_winner(batch)
        protected={n for n in names if (folder/(n+'.rare.json')).exists()}
        if winner and winner['profile'] in protected:
            name=winner['profile']; profile=safe_profile(name)
            ready=read_json(folder/(name+'.ready.json'))
            state=read_json(folder/(name+'.status.json')) or {}
            if not ready and state.get('state')!='battle ended without capture':
                # A static/gift encounter or interrupted auto-catch may need
                # manual completion. Only the winning GUI is displayed.
                print(f'Opening winner {name}; catch it and save in-game. Close if you want to cancel.',flush=True)
                env=base_env.copy(); env['POKEBOT_TURBO_HANDOFF']='1'
                for key in ('POKEBOT_STARTER_BATCH_CHILD','POKEBOT_WILD_BATCH_CHILD','POKEBOT_STATIC_BATCH_CHILD','POKEBOT_GRID_COMPACT'):
                    env.pop(key,None)
                if view: view.hide()
                p=launch_process(name,'Manual',env,folder/(name+'.log'),headless=False)
                p.wait(); ready=read_json(folder/(name+'.ready.json'))
            if ready:
                if view:
                    view.update(hunt_seconds(c),counters.total,len(counters.pids),'Verifying capture and saving…')
                    view.show()
                if ready.get('profile')!=name or ready.get('rare',{}).get('identity')!=winner.get('identity'): raise RuntimeError('Winner verification mismatch')
                verified=folder/(name+'.verified.sav')
                if digest(verified)!=ready['hashes'][FILES[0]]: raise RuntimeError('Verified flash changed')
                validate_state(profile/FILES[1])
                verify_collection((folder/'baseline.sav').read_bytes(),verified.read_bytes(),winner['identity'])
                verify_collection((source/FILES[0]).read_bytes(),verified.read_bytes(),winner['identity'])
                # Process has exited; no mapped save file is still in use.
                shutil.copy2(verified,profile/FILES[0])
                backup=source/'hunt_backups'/batch
                archive=source/'hunt_archive'/batch
                archive.mkdir(parents=True,exist_ok=False)
                # Keep all winner files in a separate archive, not on top of
                # the main profile's stats/config/history.
                shutil.copytree(profile,archive/name,ignore=shutil.ignore_patterns('.turbo.lock','__pycache__'))
                for ext in ('.rare.json','.ready.json','.status.json'):
                    if (folder/(name+ext)).exists(): shutil.copy2(folder/(name+ext),archive/(name+ext))
                backup_and_promote(source,profile,c['expected'],ready,backup)
                result=f"{winner['species']} {'(shiny)' if winner['shiny'] else '(perfect IV)'} saved and promoted | Hunt time: {winner['elapsed']}"
                # Delete promoted worker only after verified archive + promotion.
                # Export only the verified, caught Pokémon to the main export folder.
                exports=source/'pokemon'; exports.mkdir(exist_ok=True)
                caught=profile/'pokemon'/('CAUGHT-'+winner['pokemon_pid']+'.pk3')
                try:
                    published = publish_verified_export(verified.read_bytes(), winner['identity'], exports, caught)
                    print(f'Exported captured Pokémon: {published.name}', flush=True)
                except (OSError, ValueError, IndexError, KeyError) as exc:
                    # The verified save and complete winner archive are already safe.
                    # Keep the original worker too if the convenience export fails.
                    result += f' | Export warning: {exc}; winner retained'
                    print(result, flush=True)
                else:
                    shutil.rmtree(profile); protected.discard(name)
                atomic_json(archive/'result.json',{'result':result,'encounters':counters.total,'unique_pids':len(counters.pids),'winner':winner})
                # A verified promotion is a portable in-game save. Sync only the
                # main profile while the supervisor still owns its lock.
                try:
                    from single_cloud import auto_export_path
                    from cloud_save import log as cloud_log, mark_saved, local_save
                    mark_saved(source,local_save(source))
                    cloud_result=auto_export_path(source)
                    if cloud_result:
                        result += ' | '+cloud_result; cloud_log(source,cloud_result)
                except Exception as exc:
                    result += ' | Cloud export skipped: '+str(exc)
                    cloud_log(source,result)

            else: result=f"{winner['species']} was not verified as caught and saved. Original unchanged; winning profile preserved: {name}"
        # Only remove THIS batch's known, stopped, non-rare successful workers.
        for name in names:
            p=procs.get(name)
            st=read_json(folder/(name+'.status.json')) or {}
            if name not in protected and p is not None and p.poll()==0 and st.get('state')=='stopped':
                shutil.rmtree(safe_profile(name)); (folder/(name+'.log')).unlink(missing_ok=True)
        atomic_json(folder/'result.json',{'result':result,'preserved':sorted(protected),'total':counters.total,'unique_pids':len(counters.pids)})
        # Retain rare markers and recovery logs; remove compact telemetry only
        # after a normal batch completion. Old user data is never removed here.
        for n in names:
            if n not in protected and not (ROOT/'profiles'/n).exists():
                (folder/(n+'.bin')).unlink(missing_ok=True); (folder/(n+'.log')).unlink(missing_ok=True)
                (folder/(n+'.verified.sav')).unlink(missing_ok=True)
        print(result,flush=True)
        if protected: print('Other preserved/recovery profiles: '+', '.join(sorted(protected)),flush=True)
    except BaseException as exc:
        (folder/'stop').touch(); reopen=False
        print('Background hunt stopped safely: '+str(exc),flush=True)
        print('All remaining profiles retained. Inspect '+str(folder),flush=True)
        # Never reopen source while workers may still be saving.
        deadline=time.monotonic()+15
        while any(p.poll() is None for p in procs.values()) and time.monotonic()<deadline:
            if view:
                try: view.pump()
                except Exception: pass
            time.sleep(.2)
        raise
    finally: lock.close()
    if reopen:
        if view:
            view.update(hunt_seconds(c),counters.total,len(counters.pids),"Reopening main profile…")
            view.show()
        env=os.environ.copy()
        for k in list(env):
            if k.startswith('POKEBOT_') and ('BATCH' in k or 'TURBO' in k or k=='POKEBOT_STARTER_CHOICE'): env.pop(k,None)
        env['POKEBOT_TURBO_RESULT']=result
        env['POKEBOT_QUIET_START']='1'
        launch_process(source.name,'Manual',env,folder/'reopened.log',headless=False)
        print('Main profile reopened in Manual mode.',flush=True)
    if view: view.close()

if __name__=='__main__':
    view=None
    try:
        folder=Path(sys.argv[1]).resolve()
        view=Progress(folder)
        main(folder,view)
    except BaseException as e:
        import traceback; traceback.print_exc()
        try:
            from tkinter import messagebox
            if view: view.root.deiconify()
            messagebox.showerror('PokéBot — Hunt stopped',f'{e}\n\nAll remaining profiles retained. See the supervisor.log in {sys.argv[1]}')
            if view: view.close()
        except Exception: pass
        sys.exit(1)
