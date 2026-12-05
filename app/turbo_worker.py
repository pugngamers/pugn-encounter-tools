"""Worker lifecycle hooks; only active in the new background batches."""
from __future__ import annotations
import os, time, hashlib, sys
from pathlib import Path
from turbo_common import ROOT, ENV, EVENT, FILES, atomic_json, read_json, digest, classify, verify_collection, hunt_seconds
from starter_batch_coordinator import claim_winner, read_winner
BATCH = os.getenv(ENV, '')
ACTIVE = bool(BATCH)
HANDOFF = os.getenv('POKEBOT_TURBO_HANDOFF') == '1'
FOLDER = ROOT/'shared_monitor_data'/'turbo'/BATCH if ACTIVE else None
CONFIG = read_json(FOLDER/'config.json') if ACTIVE else None
if ACTIVE and (not CONFIG or CONFIG.get('batch') != BATCH): raise RuntimeError('Missing background hunt configuration')
TARGETS = frozenset(CONFIG['targets']) if ACTIVE and CONFIG['targets'] is not None else None
_rare = None
_outcome = None
_stream = None
_next = 0.0
_next_status = 0.0
_next_flush = 0.0
_started = time.monotonic()
_count = 0
_rare_recorded = False
_perf_wall=None
_perf_cpu=None
_perf_count=0


def configure():
    from modules.context import context
    if not ACTIVE: return
    cfg=context.config
    # BaseConfig objects may be frozen in ConfZ; use Pydantic model copies.
    cfg.http=cfg.http.model_copy(update={'http_server':cfg.http.http_server.model_copy(update={'enable':False})})
    logging={'desktop_notifications':False,'shiny_gifs':False,'tcg_cards':False}
    if not HANDOFF:
        logging.update(log_encounters_to_console=False,log_encounters=False,
            save_pk3=cfg.logging.save_pk3.model_copy(update={'shiny':True,'custom':True}),
            create_save_state_for_shiny=True)
        cfg.battle=cfg.battle.model_copy(update={'auto_catch':True,'save_after_catching':True})
        cfg.cheats=cfg.cheats.model_copy(update={'random_soft_reset_rng':False,'faster_pickup':False})
    cfg.logging=cfg.logging.model_copy(update=logging)


def start():
    global _stream,_rare
    if not ACTIVE: return
    from modules.context import context
    name=context.profile.path.name
    _stream=(FOLDER/(name+'.bin')).open('ab',buffering=65536)
    if HANDOFF:
        _rare=read_json(FOLDER/(name+'.rare.json'))
        if not _rare: raise RuntimeError('Cannot resume winner: missing encounter record')
        context.message=f"Found { _rare['species'] } | Hunt time: {_rare['elapsed']} | Catch and save in-game to return to main profile."
    status('manual recovery' if HANDOFF else 'hunting')


def decision(pokemon):
    return classify(pokemon,TARGETS)


def record(encounter):
    global _count, _rare_recorded
    if not ACTIVE or HANDOFF or _stream is None: return
    if getattr(encounter,"_background_counted",False):return
    p=encounter.pokemon
    s,perfect,wanted=decision(p)
    if wanted and _rare_recorded and _rare and p.data[:8].hex()==_rare["identity"]: return
    eligible = TARGETS is None or p.species.name in TARGETS
    _stream.write(EVENT.pack(p.personality_value, p.species.index, int(s)|int(perfect)*2|int(wanted)*4|int(eligible)*8))
    encounter._background_counted=True
    _count+=1
    from wild_rng_diversity import observe_pid
    observe_pid(p.personality_value)
    if wanted: _rare_recorded=True; _stream.flush()


def note_interest(encounter):
    global _rare
    if not ACTIVE or HANDOFF or _rare: return
    from modules.context import context
    p=encounter.pokemon
    s,perfect,wanted=decision(p)
    if not wanted: return
    seconds=int(hunt_seconds(CONFIG))
    h,r=divmod(seconds,3600); m,sec=divmod(r,60)
    _rare=dict(profile=context.profile.path.name,session=context.profile.path.name,
               pid_process=os.getpid(),pokemon_pid=f'{p.personality_value:08X}',
               identity=p.data[:8].hex(),species=p.species.name,species_index=p.species.index,
               shiny=s,perfect=perfect,kind=encounter.type.name,elapsed=f'{h:02d}:{m:02d}:{sec:02d}',
               nature=p.nature.name,ivs=p.ivs.sum(),batch=BATCH)
    # A separate marker for EVERY desirable find, before peers stop. The
    # supervisor never deletes any profile with this marker.
    atomic_json(FOLDER/(_rare['profile']+'.rare.json'),_rare)
    claim_winner(BATCH,_rare)
    record(encounter)
    status('rare encounter')


def battle_ended(outcome):
    global _outcome
    if ACTIVE and _rare is not None: _outcome=outcome.name


def status(state, durable=True):
    if not ACTIVE: return
    from modules.context import context
    global _perf_wall,_perf_cpu,_perf_count
    now=time.monotonic(); cpu=time.process_time()
    dt=now-_perf_wall if _perf_wall is not None else 0
    rate=(_count-_perf_count)*60/dt if dt>0 else 0
    usage=(cpu-_perf_cpu)*100/dt if dt>0 and _perf_cpu is not None else 0
    _perf_wall,_perf_cpu,_perf_count=now,cpu,_count
    atomic_json(FOLDER/(context.profile.path.name+'.status.json'),
                {'state':state,'pid':os.getpid(),'time':time.time(),'count':_count,'message':str(context.message)[:200],
                 'fps':context.emulator.get_current_fps() if context.emulator else 0,
                 'encounters_per_min':round(rate,1),'cpu_percent':round(usage,1)},durable=durable)


def _saved_match():
    from modules.save_data import get_save_data
    save=get_save_data()
    if save is None: return None
    def match(p):
        return not p.is_empty and p.is_valid and not p.is_egg and p.data[:8].hex()==_rare['identity'] and p.species.index==_rare['species_index'] and (not _rare['shiny'] or p.is_shiny) and (not _rare['perfect'] or p.ivs.sum()==186)
    for p in save.get_party():
        if match(p): return p
    for box in save.get_pokemon_storage().boxes:
        for slot in box.slots:
            if match(slot.pokemon): return slot.pokemon
    return None


def _saved_contains():
    from modules.context import context
    if _saved_match() is None: return False
    try:
        return verify_collection((FOLDER/"baseline.sav").read_bytes(),context.emulator.read_save_data(),_rare["identity"])
    except ValueError:
        return False


def _finish(state, verified=False):
    """Only a verified flash capture may emit a ready marker. Close safely."""
    try:
        _finish_impl(state, verified)
    except Exception:
        import traceback
        traceback.print_exc()
        sys.stdout.flush(); sys.stderr.flush()
        os._exit(2)

def _finish_impl(state, verified=False):
    from modules.context import context
    name=context.profile.path.name
    context.emulator.reset_held_buttons()
    if state != "stopped" or _rare is not None:
        context.emulator.shutdown()
    if verified:
        flash=context.emulator.read_save_data()
        if len(flash)!=131072 or not _saved_contains(): raise RuntimeError('Capture not verified in flash')
        # Separate immutable verified flash copy, used only once process exits.
        path=FOLDER/(name+'.verified.sav'); path.write_bytes(flash)
        caught=_saved_match()
        exports=context.profile.path/"pokemon"; exports.mkdir(exist_ok=True)
        (exports/("CAUGHT-"+_rare["pokemon_pid"]+".pk3")).write_bytes(caught.to_pk3())
        atomic_json(FOLDER/(name+'.ready.json'),{'profile':name,'rare':_rare,
              'hashes':{FILES[0]:digest(path),FILES[1]:digest(context.profile.path/FILES[1])}})
    if _rare is not None:
        from modules.files import get_rng_state_history, write_file
        history=get_rng_state_history()
        if history:
            import json
            write_file(context.profile.path/"soft_reset_frames.json",json.dumps(list(history)))
    if _stream: _stream.flush(); _stream.close()
    if context.stats: context.stats._connection.commit(); context.stats._connection.close()
    status(state)
    context.emulator=None
    sys.stdout.flush(); sys.stderr.flush()
    os._exit(0)


def tick(frame):
    """Called between listener handling and next controller step."""
    global _next,_next_status,_next_flush
    if not ACTIVE: return
    from modules.context import context
    from modules.memory import GameState
    now=time.monotonic()
    can_finish = (_rare is not None and frame.game_state == GameState.OVERWORLD and not frame.script_stack and
                  not any("startmenu" in t or "savegame" in t for t in frame.active_tasks))
    # Stop before the root hunting generator starts another encounter.
    if _rare is not None and not HANDOFF and _outcome is not None and can_finish and len(context.controller_stack)<=1:
        from modules.player import player_avatar_is_controllable
        if _outcome=='Caught' and _saved_contains() and player_avatar_is_controllable(): _finish('caught and saved',True)
        if _outcome!='Caught': _finish('battle ended without capture')
        # Catch succeeded but save has not completed (or failed); open recovery UI.
        _finish('manual recovery required')
    if not HANDOFF and context.bot_mode=='Manual':
        # Upstream deliberately uses Manual for static/gift encounters and
        # also enters Manual on errors. Do not leave a hidden bot idling.
        if _rare is not None: _finish('manual recovery required')
        _finish('stopped without capture')
    if now<_next: return
    _next=now+0.25
    if now>=_next_flush:
        _next_flush=now+1.0
        if _stream: _stream.flush()
        if not HANDOFF and context.stats and context.stats._connection.in_transaction:
            context.stats._commit(force=True)
    if HANDOFF:
        if can_finish and _saved_contains():
            # Verify saved data, not just the in-memory party. Wait for save
            # dialogue/menu to disappear, so the reopened main is controllable.
            from modules.player import player_avatar_is_controllable
            if player_avatar_is_controllable(): _finish('caught and saved',True)
        if _outcome is not None and _outcome!='Caught' and frame.game_state==GameState.OVERWORLD:
            _finish('battle ended without capture')
    elif _rare is None:
        if read_winner(BATCH) is not None or (FOLDER/'stop').exists() or (FOLDER/(context.profile.path.name+'.retire')).exists(): _finish('stopped')
    if now>=_next_status:
        _next_status=now+3
        if not HANDOFF and _rare is None:
            from wild_rng_diversity import update_batch_feedback
            feedback=read_json(FOLDER/(context.profile.path.name+'.diversity.json')) or {}
            update_batch_feedback(feedback.get('ratio',0.0))
        status('manual recovery' if HANDOFF else ('catching' if _rare else 'hunting'),durable=False)
