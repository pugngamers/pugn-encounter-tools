"""Shared primitives for the opt-in background hunt. No emulator dependencies."""
from __future__ import annotations
import hashlib, json, os, shutil, struct, tempfile, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent
ENV = 'POKEBOT_TURBO_BATCH'
EVENT = struct.Struct('<IHB') # PID, species index, flags (shiny, perfect, desired)
FILES = ('current_save.sav', 'current_state.ss1')


def atomic_json(path, obj, durable=True):
    path = Path(path)
    tmp = path.with_name(path.name + f'.{os.getpid()}.tmp')
    with tmp.open('w', encoding='utf-8') as f:
        json.dump(obj, f, ensure_ascii=True); f.flush()
        if durable: os.fsync(f.fileno())
    for attempt in range(6):
        try:
            os.replace(tmp, path); break
        except PermissionError:
            if attempt==5: raise
            time.sleep(0.015)


def read_json(path):
    try: return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError): return None


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def safe_profile(name):
    if not name or Path(name).name != name or name in ('.', '..') or '/' in name or '\\' in name:
        raise ValueError('Invalid profile name')
    path = ROOT / 'profiles' / name
    if path.is_symlink() or not path.is_dir(): raise ValueError('Invalid profile directory')
    return path


class ProfileLock:
    """OS-held lock, automatically released when the owning process exits."""
    def __init__(self, profile):
        self.handle = (Path(profile) / '.turbo.lock').open('a+b')
        try:
            self.handle.seek(0, 2)
            if self.handle.tell() == 0: self.handle.write(b'0'); self.handle.flush()
            self.handle.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            raise RuntimeError('Profile is already in use by another PokéBot or background hunt.')
    def close(self): self.handle.close()
    def __enter__(self): return self
    def __exit__(self, *args): self.close()


def classify(pokemon, targets):
    """A perfect Pokémon means all six IVs are 31, not merely high total."""
    perfect = pokemon.ivs.sum() == 186
    shiny = bool(pokemon.is_shiny)
    wanted = shiny and (targets is None or pokemon.species.name in targets)
    return shiny, perfect, wanted or perfect


def backup_and_promote(source, winner, expected, ready, backup_root):
    """Caller owns source lock and has verified both processes stopped.
    Copy both files with rollback. Never replace source stats or older exports.
    A durable backup is made before any modification. A crash can be recovered
    from that backup; two independent filesystem paths cannot be atomic together.
    """
    source, winner, backup_root = map(Path, (source, winner, backup_root))
    if source.resolve() == winner.resolve(): raise ValueError('Source equals winner')
    if any(digest(source / n) != expected[n] for n in FILES):
        raise RuntimeError('Original save/state changed during hunt; refusing promotion')
    if any(digest(winner / n) != ready['hashes'][n] for n in FILES):
        raise RuntimeError('Winning files changed after verification')
    backup_root.mkdir(parents=True, exist_ok=False)
    for n in FILES: shutil.copy2(source / n, backup_root / n)
    atomic_json(backup_root / 'promotion.json', {'state':'prepared','winner':winner.name})
    temp = []
    try:
        for n in FILES:
            t = source / (n + '.turbo-new'); shutil.copy2(winner / n, t); temp.append(t)
        # Drop the old state before installing the new save, so interruption
        # cannot load an old state over a new save.
        (source / FILES[1]).unlink()
        os.replace(temp[0], source / FILES[0]); os.replace(temp[1], source / FILES[1])
        if any(digest(source / n) != ready['hashes'][n] for n in FILES): raise RuntimeError('Copy check failed')
        atomic_json(backup_root / 'promotion.json', {'state':'complete','winner':winner.name})
    except BaseException:
        for n in FILES: shutil.copy2(backup_root / n, source / n)
        atomic_json(backup_root / "promotion.json", {"state":"rolled_back","winner":winner.name})
        raise
    finally:
        for t in temp: t.unlink(missing_ok=True)

# FireRed/LeafGreen's two alternating 14-sector save blocks. Independent
# validation of the actual flash image, not a .pk3 created at encounter time.
_SECTION_SIZES=(3884,3968,3968,3968,3848,3968,3968,3968,3968,3968,3968,3968,3968,2000)


def flash_sections(data):
    if len(data)!=131072: raise ValueError('Not a 128 KiB GBA flash save')
    valid=[]
    for base in (0,0xE000):
        sections={}; indexes=set()
        for i in range(14):
            sector=data[base+i*4096:base+(i+1)*4096]
            sid,check,signature,index=struct.unpack_from('<HHII',sector,0xFF4)
            if sid>=14 or sid in sections or signature!=0x08012025: break
            payload=sector[:_SECTION_SIZES[sid]]
            total=sum(x[0] for x in struct.iter_unpack('<I',payload))&0xffffffff
            if ((total>>16)+total)&0xffff!=check: break
            sections[sid]=payload; indexes.add(index)
        if len(sections)==14 and len(indexes)==1: valid.append((indexes.pop(),sections))
    if not valid: raise ValueError('Neither flash save block passes all checksums')
    if len(valid)==2 and (valid[1][0]-valid[0][0])&0xffffffff < 0x80000000: return valid[1]
    return valid[0]


def collection_ids(data):
    """Count valid party and boxed identities (PID + original trainer ID)."""
    from collections import Counter
    index,s=flash_sections(data)
    party_count=s[1][0x34]
    if party_count>6: raise ValueError('Invalid party count')
    records=[s[1][0x38+i*100:0x38+i*100+80] for i in range(party_count)]
    pc=b''.join(s[i] for i in range(5,14))
    records.extend(pc[4+i*80:4+(i+1)*80] for i in range(420))
    result=Counter()
    for p in records:
        if len(p)!=80: raise ValueError('Invalid Pokémon record length')
        if not p[19]&2: continue
        pid,ot=struct.unpack_from('<II',p)
        key=pid^ot
        words=[v[0]^key for v in struct.iter_unpack('<I',p[32:80])]
        checksum=sum((v&0xffff)+(v>>16) for v in words)&0xffff
        if checksum!=struct.unpack_from('<H',p,28)[0]: raise ValueError('Existing Pokémon checksum invalid; refusing automatic promotion')
        result[p[:8].hex()]+=1
    return index,result


def verify_collection(before,after,identity):
    _,old_sections=flash_sections(before); _,new_sections=flash_sections(after)
    if old_sections[0][:9]!=new_sections[0][:9] or old_sections[0][10:14]!=new_sections[0][10:14]:
        raise ValueError("Winning save trainer identity differs from baseline")
    old_index,old=collection_ids(before); new_index,new=collection_ids(after)
    delta=(new_index-old_index)&0xffffffff
    if not 0<delta<0x80000000: raise ValueError('Winning in-game save is not newer than the baseline')
    if old-new: raise ValueError('Winning save would remove an existing Pokémon; manual recovery required')
    if new[identity]<=old[identity]: raise ValueError('No additional captured Pokémon with the expected identity in the saved collection')
    return True


def validate_state(path):
    """Check the PNG container, CRCs and embedded compressed mGBA state."""
    import zlib
    raw=Path(path).read_bytes()
    if raw[:8]!=b'\x89PNG\r\n\x1a\n': raise ValueError('Invalid mGBA PNG state')
    cursor=8; found=False; ended=False
    while cursor+12<=len(raw):
        n=struct.unpack_from('>I',raw,cursor)[0]
        if cursor+12+n>len(raw): raise ValueError('Truncated emulator state')
        typ=raw[cursor+4:cursor+8]; payload=raw[cursor+8:cursor+8+n]
        crc=struct.unpack_from('>I',raw,cursor+8+n)[0]
        if zlib.crc32(typ+payload)&0xffffffff!=crc: raise ValueError('Corrupt emulator state chunk')
        if typ==b'gbAs':
            if len(zlib.decompress(payload))<1000: raise ValueError('Empty embedded mGBA state')
            found=True
        cursor+=12+n
        if typ==b'IEND': ended=True; break
    if not found or not ended: raise ValueError('Missing embedded emulator state')
    return True


def hunt_seconds(config):
    start=config.get('started_monotonic')
    return max(0,time.monotonic()-start if start is not None else time.time()-config['started'])


# B77/B78: independent profile processes; no shared emulator or save writers.
INSTANCE_ENV="PUGN_MANAGED_INSTANCE"
MANAGER_ENV="PUGN_INSTANCE_MANAGER"

def instance_budget(logical=None):
    """Reserve a logical CPU per UI/timeline, then share remaining screening capacity."""
    if logical is None:
        try:
            import psutil
            logical=len(psutil.Process().cpu_affinity())
        except (ImportError,AttributeError,OSError,NotImplementedError):
            logical=os.cpu_count() or 1
    logical=max(1,int(logical))
    slots=min(4,max(1,logical//2))
    cap=min(24,max(1,(logical-slots)//slots))
    return slots,cap

def instance_root(root=ROOT):
    p=Path(root)/"shared_monitor_data"/"multi_instances"
    p.mkdir(parents=True,exist_ok=True)
    return p

def acquire_instance_slot(root=ROOT,logical=None):
    """Child owns the OS lock until it exits, including after manager exit."""
    slots,_=instance_budget(logical)
    base=instance_root(root)
    for n in range(1,slots):
        folder=base/f"slot-{n}"
        folder.mkdir(exist_ok=True)
        try:lock=ProfileLock(folder)
        except RuntimeError:continue
        return n,lock
    raise RuntimeError("All managed instance slots are occupied.")

def active_instance_slots(root=ROOT):
    base=Path(root)/"shared_monitor_data"/"multi_instances"
    if not base.is_dir():return 0
    count=0
    for folder in base.glob("slot-*"):
        if not folder.is_dir():continue
        try:
            with ProfileLock(folder):pass
        except RuntimeError:count+=1
    return count

def managed_worker_cap(requested,root=ROOT,logical=None,env=None):
    """Cap new native searches only; leave persisted user settings intact."""
    env=os.environ if env is None else env
    requested=int(requested)
    if not 0<=requested<=24:raise ValueError("Worker cap must be 0–24.")
    if not (env.get(INSTANCE_ENV) or env.get(MANAGER_ENV) or active_instance_slots(root)):
        return requested
    _,cap=instance_budget(logical)
    return min(requested,cap) if requested else cap

def validate_instance_profile(profile):
    """Local original-game profiles only; don't share cloud, trade or save writers."""
    from cloud_save import load_settings,IMPORT_PENDING
    p=Path(profile.path)
    if p.name.startswith("_") or p.is_symlink() or profile.rom.is_unbound:
        raise ValueError("Managed instances require an ordinary local original-game profile.")
    settings=load_settings(p)
    if any(settings.get(k) for k in ("auto_upload","auto_download","restore_once")):
        raise ValueError("Disable cloud synchronization on the secondary profile first.")
    if any((p/name).exists() for name in (IMPORT_PENDING,".celio-pending.json")):
        raise ValueError("Finish pending cloud imports or trades before opening another instance.")
    return p

def launch_instance(profile,root=ROOT):
    """Launch an independent GUI; child repeats profile/slot checks before opening a save."""
    import sys,subprocess,uuid
    root=Path(root).resolve()
    p=validate_instance_profile(profile).resolve()
    if p.parent!=(root/"profiles").resolve():
        raise ValueError("Profile must belong to this installation.")
    with ProfileLock(p):pass # preflight only; child acquires authoritative lock
    slots,_=instance_budget()
    if slots<=1 or active_instance_slots(root)>=slots-1:
        raise RuntimeError("No additional instance slots available.")
    try:
        import psutil
        if psutil.virtual_memory().available<768*1024*1024:
            raise RuntimeError("Less than 768 MiB available RAM; close other applications first.")
    except ImportError:pass
    env=dict(os.environ)
    for k in ("PBTURBO_SPLASH_READY","POKEBOT_TURBO_BATCH","POKEBOT_TURBO_HANDOFF","POKEBOT_TURBO_RESULT",MANAGER_ENV):
        env.pop(k,None)
    env.update({INSTANCE_ENV:"1","POKEBOT_QUIET_START":"1"})
    log=instance_root(root)/(uuid.uuid4().hex+".log")
    args=[sys.executable,str(root/"pokebot.py"),p.name,"--no-audio"]
    with log.open("xb") as stream:
        child=subprocess.Popen(args,cwd=root,env=env,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,
             creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)|getattr(subprocess,"BELOW_NORMAL_PRIORITY_CLASS",0))
    return child,log
