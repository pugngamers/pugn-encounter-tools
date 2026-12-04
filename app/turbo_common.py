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
