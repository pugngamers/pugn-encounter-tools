"""Single authoritative cloud battery save. No history, time or collection ordering.
The synced folder is not a distributed lock or proof of remote upload. Caller
holds local profile lock. Backups are local; never delete before verified commit.
"""
from pathlib import Path
import json, os, uuid
from cloud_save import (CloudError, SAVE, STATE, RECEIPT, IMPORT_PENDING, MAX_BYTES,
    MAX_REVISIONS, HEX, sha, canonical, read_obj, read_limited, key_for, root_folder,
    local_save, validate_save, revision, decode_record, restore_bytes, write_bytes,
    atomic_json, saved_clock, enabled_profile, load_settings, log)

CURRENT='current.json'
SESSION='.cloud-single-session.json'
UNSYNCED='.cloud-single-unsynced.json'

class ApprovalRequired(CloudError):
    def __init__(self,message,signature):
        super().__init__(message); self.signature=signature


def parse_current(path,key):
    raw=read_limited(path,MAX_BYTES); rec=json.loads(raw)
    if not isinstance(rec,dict) or rec.get('single_format')!=1:
        raise CloudError('Current cloud file is not in the single-save format.')
    checksum=rec.get('record_sha256')
    if checksum!=sha(canonical({k:v for k,v in rec.items() if k!='record_sha256'})):
        raise CloudError('Current cloud file failed record integrity verification.')
    meta,data=decode_record(path,key,allow_renamed=True)
    if sha(raw)!=sha(read_limited(path,MAX_BYTES)) or canonical(rec)!=canonical({**meta,'save':rec['save']}):
        raise CloudError('Cloud file changed during validation. Retry after Drive syncs.')
    if meta['parents']!=[]: raise CloudError('Current cloud file unexpectedly contains revision parents.')
    return sha(raw),meta,data


def pending(path):
    return (Path(path)/UNSYNCED).exists()


def mark_unsynced(path,reason):
    atomic_json(Path(path)/UNSYNCED,{'reason':str(reason)[:2000]})


def clear_unsynced(path):
    (Path(path)/UNSYNCED).unlink(missing_ok=True)


class SingleStore:
    def __init__(self,path,key,folder):
        self.path=Path(path); self.key=key; self.root=root_folder(folder,path,key)
        self.dir=self.root/key; self.file=self.dir/CURRENT
        if self.dir.is_symlink() or (self.dir.exists() and not self.dir.is_dir()):
            raise CloudError('Unexpected cloud profile folder.')
        self.session=read_obj(self.path/SESSION,{})
        if self.session.get('profile')!=key or self.session.get('folder')!=str(self.root): self.session={}
    def files(self):
        if self.dir.is_symlink(): raise CloudError('Unexpected cloud profile folder.')
        files=sorted(self.dir.glob('*.json')) if self.dir.is_dir() else []
        if len(files)>MAX_REVISIONS: raise CloudError('Too many legacy revisions; back up this profile folder first.')
        out={}
        for f in files:
            if f.is_symlink() or not f.is_file(): raise CloudError('Unexpected cloud file: '+f.name)
            raw=read_limited(f,MAX_BYTES)
            if f.name!=CURRENT:
                # Only remove files identifiable as this profile's save revisions.
                # A damaged hash-named legacy revision can still be backed up.
                try: obj=json.loads(raw)
                except (ValueError,UnicodeError): obj=None
                if isinstance(obj,dict) and obj.get('profile') not in (None,self.key):
                    raise CloudError('Another profile’s file is present: '+f.name)
                if not HEX.fullmatch(f.stem) and not (isinstance(obj,dict) and obj.get('profile')==self.key and 'save' in obj):
                    raise CloudError('Unrecognized JSON file; not deleted: '+f.name)
            out[f.name]=raw
        return out
    @staticmethod
    def signature(files): return sha(canonical({name:sha(raw) for name,raw in files.items()}))
    def remember(self,token,data):
        obj={'profile':self.key,'folder':str(self.root),'token':token,'sha256':sha(data) if data is not None else None}
        atomic_json(self.path/SESSION,obj); self.session=obj
    def read(self):
        if not self.root.is_dir(): raise CloudError('Cloud folder is unavailable.')
        if self.file.is_symlink(): raise CloudError('Unexpected cloud save link.')
        if not self.file.exists():
            if self.files(): return 'migration',None,None,None
            if self.session.get('token') or (self.path/RECEIPT).exists():
                return 'missing',None,None,None
            return 'empty',None,None,None
        token,meta,data=parse_current(self.file,self.key)
        return 'ready',token,meta,data
    def restore(self,expected_token):
        status,token,meta,data=self.read()
        if status!='ready' or token!=expected_token: raise CloudError('Cloud save changed during loading. Reopen and retry.')
        old=local_save(self.path)
        if old!=data:
            restore_bytes(self.path,self.key,token,data,saved_at_ns=meta.get('saved_at_ns'))
        else:
            # Identical data: boot policy ignores stale emulator snapshots.
            receipt={'profile':self.key,'revision':token,'sha256':sha(data)}
            if meta.get('saved_at_ns') is not None: receipt['saved_at_ns']=meta['saved_at_ns']
            atomic_json(self.path/RECEIPT,receipt)
        self.remember(token,data); clear_unsynced(self.path)
        return f'Cloud save #{meta["index"]} restored from {meta["device"]}. Choose Continue.'
    def publish(self,data,*,approved=None):
        if data is None: raise CloudError('Save normally in-game before closing or exporting.')
        idx,trainer=validate_save(data)
        files=self.files(); sig=self.signature(files); old=files.get(CURRENT); oldtoken=sha(old) if old is not None else None
        valid=None
        if old is not None:
            try:
                observed,meta,valid=parse_current(self.file,self.key)
                if observed!=oldtoken: raise CloudError('Cloud changed during validation; retry.')
                if meta['trainer']!=trainer: raise CloudError('Cloud save belongs to a different trainer.')
            except Exception as e:
                if valid is not None: raise
                # Never replace a readable record from a different profile.
                try: obj=json.loads(old)
                except (ValueError,UnicodeError): obj={}
                if isinstance(obj,dict) and obj.get('profile') not in (None,self.key): raise CloudError('Cloud file belongs to another profile.') from e
        if approved is not None and approved!=sig: raise CloudError('Cloud folder changed after confirmation. Review again.')
        extras=[n for n in files if n!=CURRENT]
        # A same-payload retry is safe; otherwise require confirmation if the
        # session never loaded this particular cloud version, or migration is needed.
        reason=None
        if old is None and (extras or self.session.get('token') or (self.path/RECEIPT).exists()):
            reason='This profile has legacy saves or a missing current cloud file. Publish from the computer with the correct progress to establish the single cloud save.'
        elif old is not None and valid is None: reason='The current cloud save is damaged. Replace it with this computer’s validated save?'
        elif old is not None and valid!=data and self.session.get('token')!=oldtoken:
            reason='The cloud file changed or was not loaded by this session. Confirm this computer has the save you want to keep.'
        if old is not None and extras and approved is None:
            for name in extras:
                try: obj=json.loads(files[name])
                except (ValueError,UnicodeError): continue
                if isinstance(obj,dict) and obj.get('single_format')==1 and obj.get('sha256')!=sha(data):
                    reason='Drive created a separate conflicting cloud copy. Confirm the local save should replace all cloud copies; they will be backed up locally.'
                    break
        if reason and approved!=sig: raise ApprovalRequired(reason,sig)
        self.dir.mkdir(exist_ok=True)
        if self.dir.is_symlink(): raise CloudError('Unexpected cloud profile folder.')
        # Preserve all displaced files outside Drive, even corrupted legacy files.
        if files and (valid!=data or extras):
            backup=self.path/'cloud_backups'/('cloud-publish-'+uuid.uuid4().hex); backup.mkdir(parents=True)
            for name,raw in files.items():
                write_bytes(backup/name,raw)
                if (backup/name).read_bytes()!=raw: raise CloudError('Could not verify local cloud backup.')
        if self.signature(self.files())!=sig: raise CloudError('Cloud folder changed while backing up. Retry after Drive finishes syncing.')
        if valid!=data:
            _,rec=revision(self.key,[],data,saved_at_ns=saved_clock(self.path,data))
            rec['single_format']=1; rec['record_sha256']=sha(canonical(rec)); raw=canonical(rec)
            # Atomic replacement; original remains until the complete file is ready.
            write_bytes(self.file,raw)
        else: raw=old
        token,meta,verified=parse_current(self.file,self.key)
        if token!=sha(raw) or verified!=data: raise CloudError('Cloud replacement could not be verified. Recovery copies retained.')
        # Only now remove exactly the backed-up legacy files, never other profiles.
        for name in extras:
            f=self.dir/name
            if not f.exists(): continue
            if f.is_symlink() or read_limited(f,MAX_BYTES)!=files[name]: raise CloudError('A legacy cloud file changed during cleanup. Retry; backup retained.')
            if sha(read_limited(self.file,MAX_BYTES))!=token: raise CloudError('Current cloud save changed during cleanup. Retry.')
            f.unlink()
        final=self.files()
        if set(final)!={CURRENT} or sha(final[CURRENT])!=token: raise CloudError('Cloud cleanup not complete; retry after Drive syncs.')
        self.remember(token,data)
        receipt={'profile':self.key,'revision':token,'sha256':sha(data)}
        if meta.get('saved_at_ns') is not None: receipt['saved_at_ns']=meta['saved_at_ns']
        atomic_json(self.path/RECEIPT,receipt); clear_unsynced(self.path)
        return f'Cloud save #{idx} verified in Drive folder (one current file). Wait for Google Drive to finish uploading.'


def should_export(profile):
    if not enabled_profile(profile): return False
    c=load_settings(profile.path)
    return c['auto_upload'] and not c['restore_once'] and not any((profile.path/n).exists() for n in (IMPORT_PENDING,'.celio-pending.json'))


def store_for(profile,settings=None):
    c=load_settings(profile.path) if settings is None else settings
    return SingleStore(profile.path,key_for(profile),c['folder'])


def auto_export(profile,*,approved=None):
    if not should_export(profile): return ''
    return store_for(profile).publish(local_save(profile.path),approved=approved)


def auto_export_path(path):
    path=Path(path); c=load_settings(path)
    if path.name.startswith('_') or not c['auto_upload'] or c['restore_once']: return ''
    from modules.profiles import load_profile
    profile=load_profile(path)
    try: return auto_export(profile)
    except Exception as e:
        mark_unsynced(path,e); raise
