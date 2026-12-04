"""Cloud profiles use the validated battery save, never implicit emulator RAM.
This policy is evaluated before constructing the native emulator. Workers
and non-cloud profiles preserve their original resume behavior.
"""
from pathlib import Path
from cloud_save import (SAVE, STATE, load_settings, enabled_profile, local_save,
                        sha, write_bytes, log, saved_clock, save_clock_label)
from turbo_common import collection_ids


def boot_plan(profile, *, headless=False, restored=False):
    """Return (resume_state, expected_flash, description). No native calls."""
    if headless or not enabled_profile(profile):
        return True, None, ''
    try:
        settings=load_settings(profile.path)
    except Exception:
        # A corrupt settings file is not permission to load an old snapshot.
        settings={'auto_upload':True}
    if not (restored or settings.get('auto_upload') or settings.get('auto_download') or settings.get('restore_once')):
        return True, None, ''
    data=local_save(profile.path)
    if data is None:
        if (profile.path/STATE).exists():
            raise RuntimeError('Cloud profile has an emulator snapshot but no valid in-game save. Back up this profile; disable cloud sync or restore a valid save before opening.')
        return False,None,'No in-game save yet. Save normally before cloud export.'
    state=profile.path/STATE
    if state.exists():
        raw=state.read_bytes()
        folder=profile.path/'states'; folder.mkdir(exist_ok=True)
        target=folder/('cloud-preserved-'+sha(raw)+'.ss1')
        if not target.exists(): write_bytes(target,raw)
        if target.read_bytes()!=raw: raise RuntimeError('Could not preserve old emulator snapshot; startup stopped.')
    idx,ids=collection_ids(data)
    return False,data,f'In-game save #{idx} · {sum(ids.values())} Pokémon · {sha(data)[:12]} · {save_clock_label(saved_clock(profile.path,data))}. Choose Continue. Old emulator snapshots not loaded.'


def verify_disk(profile,expected):
    if expected is not None and local_save(profile.path)!=expected:
        raise RuntimeError('Battery save changed during emulator startup. Cloud export stopped; check profile backups.')
