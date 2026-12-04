"""Recover an interrupted promotion, only with no running profile process."""
from pathlib import Path
from datetime import datetime
import shutil, os
from turbo_common import ROOT, ProfileLock, read_json, atomic_json, FILES, collection_ids

def main():
    pending=[]
    for profile in (ROOT/'profiles').iterdir():
        if profile.is_dir() and not profile.is_symlink():
            for journal in (profile/'hunt_backups').glob('*/promotion.json'):
                if (read_json(journal) or {}).get('state')=='prepared': pending.append((profile,journal))
    if not pending: print('No interrupted promotion found.'); return
    for i,(profile,journal) in enumerate(pending,1): print(i,profile.name,journal.parent.name)
    i=int(input('Number to restore (0 cancels): '))
    if i==0:return
    if not 1<=i<=len(pending): raise ValueError('Invalid selection')
    profile,journal=pending[i-1]; backup=journal.parent
    with ProfileLock(profile):
        if (read_json(journal) or {}).get('state')!='prepared': raise RuntimeError('Promotion is no longer pending.')
        collection_ids((backup/FILES[0]).read_bytes())
        if not (backup/FILES[1]).is_file(): raise RuntimeError('Missing state backup')
        if input('Type RESTORE to restore the pre-hunt save/state: ')!='RESTORE':return
        current=backup/('interrupted-files-'+datetime.now().strftime('%Y%m%d-%H%M%S'))
        current.mkdir()
        for n in FILES:
            if (profile/n).exists(): shutil.copy2(profile/n,current/n)
            shutil.copy2(backup/n,profile/(n+'.restore'))
        (profile/FILES[1]).unlink(missing_ok=True)
        for n in FILES: os.replace(profile/(n+'.restore'),profile/n)
        atomic_json(journal,{'state':'restored'})
        print('Recovered. The interrupted files and original backup are preserved.')
if __name__=='__main__':
    try: main()
    except Exception as e: print('Recovery stopped:',e)
