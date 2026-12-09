"""Private synced-folder cloud saves. Immutable revisions, no network credentials.
Only validated FR/LG in-game flash is portable. Caller holds the profile lock.
The cloud folder is a transport, not a distributed lock. Concurrent branches
are retained and must be explicitly reconciled by the user.
"""
from __future__ import annotations
import base64, hashlib, json, os, re, socket, tempfile, time, uuid
from pathlib import Path
from turbo_common import flash_sections, collection_ids, atomic_json

SAVE='current_save.sav'; STATE='current_state.ss1'
SETTINGS='.cloud-save-settings.json'; RECEIPT='.cloud-save-receipt.json'
IMPORT_PENDING='.cloud-import-pending.json'
CLOCK='.cloud-save-clock.json'
CLOCK_TOLERANCE_NS=2_000_000_000
MAX_FUTURE_NS=300_000_000_000
MAX_BYTES=220_000; MAX_REVISIONS=4096
HEX=re.compile(r'[0-9a-f]{64}\Z')

class CloudError(RuntimeError): pass

def sha(data): return hashlib.sha256(data).hexdigest()
def canonical(obj): return json.dumps(obj,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')
def read_limited(path, maximum):
    with Path(path).open('rb') as f: data=f.read(maximum+1)
    if len(data)>maximum: raise CloudError(f'File exceeds expected size: {Path(path).name}')
    return data

def read_obj(path,default=None,limit=65536):
    try: obj=json.loads(read_limited(path,limit))
    except FileNotFoundError: return default
    if not isinstance(obj,dict): raise CloudError(f'Invalid metadata: {Path(path).name}')
    return obj

def key_for(profile):
    if not profile.rom.is_frlg or profile.path.name.startswith('_'):
        raise CloudError('Cloud saves currently support normal FireRed / LeafGreen profiles only.')
    with profile.rom.file.open('rb') as f: rom=hashlib.file_digest(f,'sha256').hexdigest()
    return sha(canonical({'name':profile.path.name.casefold(),'rom':rom}))

def load_settings(path):
    c=read_obj(Path(path)/SETTINGS,{})
    return {'folder':c.get('folder','') if isinstance(c.get('folder',''),str) else '',
            'auto_upload':c.get('auto_upload') is True,'auto_download':c.get('auto_download') is True,
            'auto_save':c.get('auto_save',True) is not False,
            'restore_once':c.get('restore_once') is True}

def save_settings(path,c): atomic_json(Path(path)/SETTINGS,c)


def set_auto_save(path,enabled):
    """Toggle independently of cloud folder availability; keep other settings."""
    c=read_obj(Path(path)/SETTINGS,{})
    c['auto_save']=bool(enabled)
    save_settings(path,c)


def default_folder():
    # Cloud storage is chosen per user/profile, independent of software updates.
    return ''

def root_folder(folder,path,key=None):
    if not folder: raise CloudError('Choose your private synced Cloud Saves folder first.')
    p=Path(folder)
    if not p.is_absolute() or not p.is_dir(): raise CloudError('Cloud folder unavailable. Check Google Drive for desktop and offline access.')
    p=p.resolve(); game=Path(path).resolve().parent.parent
    if p==game or game in p.parents or p in game.parents:
        raise CloudError('Choose a cloud folder separate from the live PokéBot installation.')
    # Accept the release folder, Cloud Saves itself, or this profile's inner
    # hash directory. Never silently treat another profile's directory as root.
    if HEX.fullmatch(p.name.lower()):
        if key is None or p.name.lower()!=key: raise CloudError('That folder belongs to another profile. Choose the parent Cloud Saves folder.')
        p=p.parent
    elif (p/'Cloud Saves').is_dir():
        p=(p/'Cloud Saves').resolve()
    if p==game or game in p.parents or p in game.parents:
        raise CloudError('Choose a cloud folder separate from the live PokéBot installation.')
    return p

def validate_save(data):
    index,sections=flash_sections(data)
    collection_ids(data) # validates party and box record checksums too
    # FR/LG player name + gender + original trainer ID. No dates as ordering.
    return index,sha(sections[0][:9]+sections[0][10:14])

def local_save(path):
    p=Path(path)/SAVE
    try: data=read_limited(p,131072)
    except FileNotFoundError: return None
    if not data: return None
    validate_save(data); return data

def newer(a,b): return 0<((a-b)&0xffffffff)<0x80000000

def write_bytes(path,data):
    path=Path(path); fd,tmp=tempfile.mkstemp(prefix='.cloud-',suffix='.tmp',dir=path.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
        os.replace(tmp,path)
    finally: Path(tmp).unlink(missing_ok=True)

def valid_clock(value):
    return type(value) is int and 0<value<4_102_444_800_000_000_000


def saved_clock(path,data):
    """An actual observed save time, bound to the exact flash checksum.
    Never use filesystem mtime or the time a file was downloaded/copied.
    The receipt takes precedence for restored data.
    """
    if data is None: return None
    digest=sha(data)
    for name in (RECEIPT,CLOCK):
        try: obj=read_obj(Path(path)/name,{})
        except (OSError,ValueError,CloudError): continue
        if obj.get('sha256')==digest and valid_clock(obj.get('saved_at_ns')):
            return obj['saved_at_ns']
    return None


def save_clock_label(value):
    if not valid_clock(value): return 'Save time unknown (legacy save)'
    return time.strftime('%Y-%m-%d %H:%M:%S UTC',time.gmtime(value//1_000_000_000))


def mark_saved(path,data,when_ns=None):
    """Only call after an observed changed in-game save or verified promotion."""
    validate_save(data)
    if saved_clock(path,data) is not None: return
    stamp=time.time_ns() if when_ns is None else when_ns
    if not valid_clock(stamp): raise CloudError('Invalid save timestamp.')
    atomic_json(Path(path)/CLOCK,{'sha256':sha(data),'saved_at_ns':stamp})


def observe_save(path,previous_digest,when_ns=None):
    """Record a changed, validated disk save; never refresh unchanged bytes."""
    data=local_save(path)
    if data is None: return previous_digest
    digest=sha(data)
    if digest!=previous_digest: mark_saved(path,data,when_ns)
    return digest


def clock_order(local,remote,now=None):
    if not valid_clock(local) or not valid_clock(remote): return None
    now=time.time_ns() if now is None else now
    if max(local,remote)>now+MAX_FUTURE_NS: return 0
    diff=local-remote
    return 0 if abs(diff)<=CLOCK_TOLERANCE_NS else (1 if diff>0 else -1)


def revision(key,parents,data,device=None,*,saved_at_ns=None):
    idx,trainer=validate_save(data)
    record={'schema':1,'profile':key,'parents':sorted(parents),'sha256':sha(data),'index':idx,'trainer':trainer,
            'device':(device or socket.gethostname())[:100],'created':int(time.time()),'nonce':uuid.uuid4().hex,
            'save':base64.b64encode(data).decode('ascii')}
    if saved_at_ns is not None:
        if not valid_clock(saved_at_ns): raise CloudError('Invalid save timestamp.')
        record['saved_at_ns']=saved_at_ns
    return sha(canonical(record)),record

def decode_record(file,key,*,allow_renamed=False):
    file=Path(file); rid=file.stem
    raw=read_limited(file,MAX_BYTES)
    rec=json.loads(raw)
    if not isinstance(rec,dict) or rec.get('schema')!=1 or rec.get('profile')!=key or (not allow_renamed or HEX.fullmatch(rid)) and sha(canonical(rec))!=rid:
        raise CloudError('Cloud revision is incomplete or invalid. Wait for Drive to finish syncing.')
    if rec.get('single_format')==1 and rec.get('record_sha256')!=sha(canonical({k:v for k,v in rec.items() if k!='record_sha256'})):
        raise CloudError('Single cloud save metadata checksum failed.')
    parents=rec.get('parents');
    if not isinstance(parents,list) or len(parents)>MAX_REVISIONS or len(set(parents))!=len(parents) or not all(isinstance(p,str) and HEX.fullmatch(p) for p in parents):
        raise CloudError('Invalid cloud revision parents.')
    if not isinstance(rec.get('device'),str) or len(rec['device'])>100 or type(rec.get('created')) is not int or not 0<=rec['created']<=4102444800:
        raise CloudError('Invalid cloud revision metadata.')
    if 'saved_at_ns' in rec and not valid_clock(rec['saved_at_ns']): raise CloudError('Invalid cloud save timestamp.')
    data=base64.b64decode(rec['save'],validate=True); idx,trainer=validate_save(data)
    if sha(data)!=rec.get('sha256') or idx!=rec.get('index') or trainer!=rec.get('trainer'):
        raise CloudError('Cloud save failed checksum verification.')
    # Keep metadata only in memory; re-read and revalidate selected payload at use.
    return {k:v for k,v in rec.items() if k!='save'},data

class Store:
    def __init__(self,path,key,folder):
        self.path=Path(path); self.key=key; self.root=root_folder(folder,path,key); self.dir=self.root/key
        self.records={}; self.heads=[]; self.missing_receipt=False
        if self.dir.is_symlink(): raise CloudError('Invalid cloud profile folder.')
        self.receipt=read_obj(self.path/RECEIPT,{})
        # Receipts bind to a profile identity and a revision, not a computer clock.
        if self.receipt.get('profile')!=key: self.receipt={}
    def scan(self, *, review_missing=False):
        self.missing_receipt=False
        records={}
        files=list(self.dir.glob('*.json')) if self.dir.exists() else []
        if len(files)>MAX_REVISIONS: raise CloudError('Cloud history limit reached. Keep a backup and contact support before pruning.')
        for f in files:
            # Drive may create conflict copies; do not ignore those silently.
            if not HEX.fullmatch(f.stem) or f.is_symlink(): raise CloudError(f'Unexpected cloud revision filename: {f.name}. Check Drive or use Import cloud JSON.')
            try: rec,_=decode_record(f,self.key)
            except (ValueError, KeyError, TypeError, OSError, CloudError) as e:
                raise CloudError(f'Cannot validate {f.name}: {e}. Use Import cloud JSON if needed.') from e
            records[f.stem]=rec
        parents={p for r in records.values() for p in r['parents']}
        if not parents<=records.keys(): raise CloudError('Cloud history has missing parent revisions. Wait for Drive, or use Import cloud JSON to recover a specific validated save. Automatic sync remains blocked.')
        # Topological validation (also detects impossible cyclic ancestry).
        from collections import deque
        counts={r:len(v['parents']) for r,v in records.items()}; children={r:[] for r in records}
        for r,v in records.items():
            for p in v['parents']: children[p].append(r)
        q=deque(r for r,n in counts.items() if n==0); seen=0
        while q:
            r=q.popleft(); seen+=1
            for ch in children[r]:
                counts[ch]-=1
                if not counts[ch]: q.append(ch)
        if seen!=len(records): raise CloudError('Cloud history is inconsistent.')
        # A previously synced revision disappearing is not an empty cloud.
        self.missing_receipt=bool(self.receipt.get('revision') and self.receipt['revision'] not in records)
        if self.missing_receipt and (not review_missing or not records):
            raise CloudError('Previously synced revision is missing. Wait for Drive; no save was replaced.')
        self.records=records; self.heads=sorted(set(records)-parents)
        return self
    def ancestors(self,r):
        seen=set(); todo=[r]
        while todo:
            x=todo.pop()
            if x in seen: continue
            seen.add(x); todo.extend(self.records[x]['parents'])
        return seen
    def data(self,r): return decode_record(self.dir/(r+'.json'),self.key)[1]
    def remember(self,r):
        self.receipt={'profile':self.key,'revision':r,'sha256':self.records[r]['sha256']}
        stamp=self.records[r].get('saved_at_ns')
        if valid_clock(stamp): self.receipt['saved_at_ns']=stamp
        atomic_json(self.path/RECEIPT,self.receipt)
    def matching(self,data):
        if data is None: return []
        h=sha(data); return [r for r,m in self.records.items() if m['sha256']==h]
    def classify(self,data):
        """Use actual save timestamps when both are known; ancestry for legacy data."""
        # Identical complete single-head data can reconnect a lost receipt
        # without replacing anything or making a guess based on timestamps.
        if data is not None and len(self.heads)==1 and sha(data)==self.records[self.heads[0]]['sha256']: return 'clean'
        if self.missing_receipt: return 'missing_receipt'
        if not self.heads: return 'new' if data else 'empty'
        if len(self.heads)!=1: return 'conflict'
        head=self.heads[0]; h=self.records[head]
        if data is None:
            return 'behind' if not self.receipt else 'conflict'
        idx,trainer=validate_save(data)
        if trainer!=h['trainer']: return 'conflict'
        if sha(data)==h['sha256']: return 'clean'
        if self.matching(data): return 'behind'
        local_time=saved_clock(self.path,data); remote_time=h.get('saved_at_ns')
        order=clock_order(local_time,remote_time)
        if order is not None:
            return 'ahead' if order>0 else 'behind' if order<0 else 'conflict'
        base=self.receipt.get('revision')
        if local_time is not None or remote_time is not None:
            # Migration: a device that already acknowledged this exact legacy
            # head can publish a verified new save event after its export. Other
            # unpaired legacy files must be reviewed once.
            if (remote_time is None and base==head and self.receipt.get('sha256')==h['sha256']
                    and clock_order(local_time,h['created']*1_000_000_000)==1):
                return 'ahead'
            return 'conflict' 
        if base==head and self.receipt.get('sha256')==h['sha256'] and newer(idx,h['index']): return 'ahead'
        # Both changed, first-time pairing with a different save, or rollback.
        return 'conflict'
    def publish(self,data,force=False,expected_heads=None,*,confirm_missing_receipt=False):
        if data is None: raise CloudError('Save normally in-game before exporting.')
        validate_save(data); self.scan(review_missing=True); state=self.classify(data)
        if expected_heads is not None and set(expected_heads)!=set(self.heads): raise CloudError('Cloud changed during confirmation. Review it again.')
        if state=='clean': self.remember(self.heads[0]); return 'Already up to date.'
        if self.missing_receipt and not (force and confirm_missing_receipt and expected_heads is not None):
            raise CloudError('Previously synced revision is missing. Review the cloud save or explicitly reconnect and publish this computer.')
        if self.missing_receipt and any(self.records[r]['trainer']!=validate_save(data)[1] for r in self.heads):
            raise CloudError('Cloud trainer identity differs. Recovery blocked.')
        if not force and state not in ('new','ahead'):
            raise CloudError('Cloud has a newer or conflicting save. Open the profile to review; nothing was overwritten.')
        # Force only follows a user's explicit confirmation; still never delete a branch.
        rid,rec=revision(self.key,self.heads,data,saved_at_ns=saved_clock(self.path,data))
        self.dir.mkdir(exist_ok=True)
        write_bytes(self.dir/(rid+'.json'),canonical(rec)); checked,_=decode_record(self.dir/(rid+'.json'),self.key)
        self.records[rid]=checked; self.remember(rid)
        return 'Exported to Drive folder. '+save_clock_label(rec.get('saved_at_ns'))+'. Wait for Google Drive to finish syncing.'
    def restore(self,r,expected_heads,*,reload_state=False,confirm_missing_receipt=False):
        self.scan(review_missing=confirm_missing_receipt)
        if set(expected_heads)!=set(self.heads) or r not in self.heads: raise CloudError('Cloud changed during confirmation. Review it again.')
        data=self.data(r); old=local_save(self.path)
        if self.missing_receipt and old is not None and validate_save(old)[1]!=validate_save(data)[1]:
            raise CloudError('Cloud trainer identity differs from this computer. Recovery blocked.')
        if old is not None and sha(old)==sha(data) and not reload_state:
            self.remember(r); return 'Already up to date.'
        restore_bytes(self.path,self.key,r,data,saved_at_ns=self.records[r].get('saved_at_ns'))
        self.receipt=read_obj(self.path/RECEIPT,{})
        return f'Cloud save #{self.records[r]["index"]} restored. Continue from the last in-game save; previous emulator state backed up.'


def restore_bytes(path,key,rid,data,*,saved_at_ns=None):
    """Replace only the battery save, with durable rollback and receipt."""
    path=Path(path); validate_save(data)
    old=local_save(path)
    if old is not None and validate_save(old)[1]!=validate_save(data)[1]:
        raise CloudError('Cloud trainer identity differs from this computer. Restore blocked.')
    backup=path/'cloud_backups'/(time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:10]); backup.mkdir(parents=True)
    names=(SAVE,STATE,RECEIPT); existed=[]
    for name in names:
        p=path/name
        if p.exists(): write_bytes(backup/name,p.read_bytes()); existed.append(name)
    atomic_json(backup/'restore.json',{'state':'prepared','existed':existed})
    try:
        (path/STATE).unlink(missing_ok=True)
        write_bytes(path/SAVE,data)
        if local_save(path)!=data: raise CloudError('Local save write failed verification.')
        receipt={'profile':key,'revision':rid,'sha256':sha(data)}
        if valid_clock(saved_at_ns): receipt['saved_at_ns']=saved_at_ns
        atomic_json(path/RECEIPT,receipt)
        atomic_json(backup/'restore.json',{'state':'complete','existed':existed,'revision':rid})
    except BaseException:
        rollback(path,backup); raise


def inspect_import(file,key):
    """Independent validation of one revision, even when history is unavailable.
    The filename may be a Drive conflict copy or manually renamed file. A
    content-addressed name must still match. Internal save checks always apply.
    """
    raw=read_limited(file,MAX_BYTES)
    rec=json.loads(raw)
    rid=sha(canonical(rec))
    meta,data=decode_record(file,key,allow_renamed=True)
    # Stage canonical bytes from the exact read; reject a concurrently changed file.
    if sha(canonical({**meta,'save':base64.b64encode(data).decode('ascii')}))!=rid:
        raise CloudError('Cloud file changed while being read. Try again.')
    return rid,meta,data,canonical(rec)


def queue_import(path,key,file,*,expected_local,expected_revision):
    path=Path(path)
    if (path/'.celio-pending.json').exists(): raise CloudError('Finish the queued Celio import first.')
    rid,meta,data,raw=inspect_import(file,key)
    old=local_save(path)
    if (sha(old) if old is not None else None)!=expected_local or rid!=expected_revision:
        raise CloudError('Save changed during review. Review it again.')
    if old is not None and validate_save(old)[1]!=meta['trainer']:
        raise CloudError('This cloud save belongs to a different trainer.')
    # A single atomic marker contains the exact approved data. No separate file
    # can become out of sync with the pending transaction after a power loss.
    atomic_json(path/IMPORT_PENDING,{'profile':key,'revision':rid,'before':expected_local,'record':json.loads(raw)})
    return f'Cloud save #{meta["index"]} queued. Close and reopen to restore; automatic export is skipped.'


def apply_queued_import(profile):
    path=Path(profile.path); marker=path/IMPORT_PENDING
    item=read_obj(marker,limit=MAX_BYTES+4096)
    if item is None: return ''
    key=key_for(profile); rid=item.get('revision'); rec=item.get('record')
    if item.get('profile')!=key or not isinstance(rid,str) or not HEX.fullmatch(rid) or not isinstance(rec,dict) or sha(canonical(rec))!=rid:
        raise CloudError('Queued cloud import failed integrity verification; no save replaced.')
    # Validate the exact staged bytes without relying on the Drive folder.
    with tempfile.TemporaryDirectory() as temp:
        staged=Path(temp)/(rid+'.json'); staged.write_bytes(canonical(rec)); meta,data=decode_record(staged,key)
    old=local_save(path); oldhash=sha(old) if old is not None else None
    receipt=read_obj(path/RECEIPT,{})
    if oldhash==sha(data) and receipt.get('revision')==rid and not (path/STATE).exists():
        pass # completed restore, interrupted before marker removal
    else:
        if oldhash!=item.get('before'):
            raise CloudError('Local save changed after import was queued. Nothing replaced. Cancel the queued import and review again.')
        restore_bytes(path,key,rid,data,saved_at_ns=meta.get('saved_at_ns'))
    c=load_settings(path); c['restore_once']=False; save_settings(path,c)
    marker.unlink()
    msg=f'Cloud save #{meta["index"]} restored from JSON. Previous save/state backed up. Continue in-game.'
    log(path,msg); return msg


def rebuild_history(profile,folder,expected_local):
    """User-approved repair only. Preserve old history as a sibling archive.

    The caller owns the profile lock and the user must stop other computers.
    Drive is not a distributed lock; a concurrent writer may still cause a
    conflict, but neither the old directory nor the staged save is deleted.
    """
    path=Path(profile.path); key=key_for(profile)
    if (path/IMPORT_PENDING).exists() or (path/'.celio-pending.json').exists():
        raise CloudError('Finish or cancel queued imports before repairing the history.')
    data=local_save(path)
    if data is None or sha(data)!=expected_local:
        raise CloudError('The local saved game changed. Review it again.')
    store=Store(path,key,folder)
    # Healthy histories should be resolved with normal review/export, not reset.
    try: store.scan(review_missing=True)
    except CloudError: pass
    else: raise CloudError('Cloud history is readable. Use normal export or review instead of archiving it.')
    token=time.strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:10]
    stage=store.root/('Recovery_'+key+'_'+token)
    archive=store.root/('Archived_'+key+'_'+token)
    stage.mkdir()
    rid,rec=revision(key,[],data,saved_at_ns=saved_clock(path,data))
    write_bytes(stage/(rid+'.json'),canonical(rec))
    decode_record(stage/(rid+'.json'),key)
    archived=False
    if store.dir.exists():
        if not store.dir.is_dir() or store.dir.is_symlink(): raise CloudError('Unexpected profile directory; repair refused.')
        os.rename(store.dir,archive); archived=True
    try:
        # On Windows rename fails if another process already created the path.
        # Never overwrite or delete a cloud directory created by another writer.
        if store.dir.exists(): raise CloudError('Cloud folder changed during repair. All recovery copies retained.')
        os.rename(stage,store.dir)
    except BaseException:
        if archived and not store.dir.exists():
            try: os.rename(archive,store.dir)
            except OSError: pass # Both paths remain recoverable; do not delete.
        raise
    # If this write fails, the new root is intact and exact-match recovery can
    # reconnect the receipt next time. Older files are still in the archive.
    store.scan(review_missing=True)
    if store.heads!=[rid] or store.data(rid)!=data:
        raise CloudError('New history changed during repair. Review it before continuing.')
    store.remember(rid)
    return f'Cloud history rebuilt from save #{rec["index"]}. '+(f'Old history archived at {archive.name}. ' if archived else '')+'Wait for Drive to finish syncing before opening another device.'


def rollback(path,backup):
    j=read_obj(backup/'restore.json'); names=(SAVE,STATE,RECEIPT); existed=j['existed']
    if not isinstance(existed,list) or not set(existed)<=set(names): raise CloudError('Invalid cloud recovery journal.')
    # Verify every backup exists before touching anything.
    data={n:(backup/n).read_bytes() for n in existed}
    for n in names:
        if n in data: write_bytes(path/n,data[n])
        else: (path/n).unlink(missing_ok=True)
    atomic_json(backup/'restore.json',{'state':'rolled_back','existed':existed})

def recover(path):
    path=Path(path)
    for j in (path/'cloud_backups').glob('*/restore.json'):
        if read_obj(j,{}).get('state')=='prepared': rollback(path,j.parent)

def enabled_profile(profile): return not os.environ.get('PUGN_MANAGED_INSTANCE') and not os.environ.get('PUGN_ISOLATED_PREVIEW') and not os.environ.get('POKEBOT_TURBO_BATCH') and not profile.path.name.startswith('_') and profile.rom.is_frlg

def auto_export(profile):
    if not enabled_profile(profile): return ''
    c=load_settings(profile.path)
    if not c['auto_upload'] or c['restore_once'] or (profile.path/IMPORT_PENDING).exists(): return ''
    return Store(profile.path,key_for(profile),c['folder']).publish(local_save(profile.path))

def auto_export_path(path):
    path=Path(path); c=load_settings(path)
    if path.name.startswith('_') or not c['auto_upload'] or c['restore_once'] or (path/IMPORT_PENDING).exists(): return ''
    from modules.profiles import load_profile
    return auto_export(load_profile(path))

def log(path, message):
    try: (Path(path)/'cloud-save-status.txt').write_text(time.strftime('%Y-%m-%d %H:%M:%S')+' '+str(message),encoding='utf-8')
    except OSError: pass
