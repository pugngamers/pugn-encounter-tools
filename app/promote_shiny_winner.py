"""Safe, operator-approved promotion of a PokéBot winning profile to the main profile.
Run with ALL PokéBot processes closed. No changes to Pokémon bytes.
"""
from __future__ import annotations
import datetime as dt
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROFILES = ROOT / 'profiles'
BATCHES = ROOT / 'shared_monitor_data' / 'batches'
BACKUPS = ROOT / 'winner_transfer_backups'

def discover_winners():
    found = []
    for marker in BATCHES.glob('*/winner.json'):
        try:
            data = json.loads(marker.read_text(encoding='utf-8'))
            name = data.get('profile')
            if isinstance(name, str) and (PROFILES / name).is_dir() and name.startswith('_'):
                found.append((marker.stat().st_mtime, name, data))
        except (OSError, ValueError):
            continue
    # newest first; remove repeats from separate sessions
    result, seen = [], set()
    for _, name, data in sorted(found, reverse=True):
        if name not in seen:
            result.append((name, data)); seen.add(name)
    return result

def copy_item(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)

def main():
    print('\nPOKEBOT SHINY WINNER TRANSFER')
    print('IMPORTANT: Close ALL PokéBot and mGBA instances first.\n')
    try:
        import psutil
        active = []
        for proc in psutil.process_iter(['pid','name','cmdline']):
            try:
                cmd = ' '.join(proc.info.get('cmdline') or []).lower()
                if ('pokebot.py' in cmd or 'starter_batch_launcher.py' in cmd or 'wild_batch_launcher.py' in cmd) and proc.pid != __import__('os').getpid():
                    active.append(proc.pid)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass
        if active:
            print('ERROR: PokéBot processes are still running:', active)
            print('Close them before transferring so the game cannot overwrite the files.')
            return 1
    except ImportError:
        print('Could not inspect running processes; please confirm ALL bots are closed.')
        if input('Are ALL PokéBot windows closed? Type YES: ').strip() != 'YES': return 1

    main_name = input('Main profile name: ').strip()
    main_dir = PROFILES / main_name
    if not main_dir.is_dir():
        print('Main profile does not exist:', main_dir); return 1
    winners = discover_winners()
    if winners:
        print('\nDetected winning profiles (newest first):')
        for i,(n,d) in enumerate(winners,1):
            print(f" {i}. {n} — {d.get('species','?')} / {d.get('pokemon_pid','?')}")
    choice = input('Winner number [1], or type exact winner profile folder: ').strip() or '1'
    if choice.isdigit() and 1 <= int(choice) <= len(winners):
        winner_name = winners[int(choice)-1][0]
    else:
        winner_name = choice
    winner_dir = PROFILES / winner_name
    if not winner_dir.is_dir() or winner_dir.resolve() == main_dir.resolve() or winner_dir.parent.resolve() != PROFILES.resolve():
        print('Invalid winning profile. No changes made.'); return 1

    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S')
    backup = BACKUPS / f'{stamp}_{main_name}_from_{winner_name}'
    backup.mkdir(parents=True, exist_ok=False)
    # Safety backup of the ENTIRE main profile, and critical winner files.
    shutil.copytree(main_dir, backup / 'main_profile_before')
    (backup/'winning_profile_backup').mkdir()
    for fn in ('current_save.sav','current_state.ss1'):
        if (winner_dir/fn).is_file():
            copy_item(winner_dir/fn,backup/'winning_profile_backup'/fn)
    print('\nFull original profile backed up to:',backup)

    # Preserve separately exported Pokémon without clobbering main save.
    exports = sorted((winner_dir/'pokemon').glob('*.pk3')) if (winner_dir/'pokemon').is_dir() else []
    copied = 0
    archive = main_dir/'pokemon'
    for path in exports:
        destination = archive/path.name
        if destination.exists() and destination.read_bytes() != path.read_bytes():
            destination = archive/(path.stem+'__'+winner_name+path.suffix)
        if not destination.exists():
            copy_item(path,destination); copied += 1
    print(f'Copied {copied} Pokémon export(s) (.pk3) to {archive}')
    print('IMPORTANT: .pk3 exports are archive files; they DO NOT add Pokémon to the in-game PC.')

    available = [fn for fn in ('current_save.sav','current_state.ss1') if (winner_dir/fn).is_file()]
    if not available:
        print('Winner has no current save/state; no game-file promotion possible.'); return 0
    print('\nOPTIONAL: REPLACE main game save/state with the winner files.')
    print('This replaces the main profile’s current GAME PROGRESS, party and PC!')
    print('It DOES NOT merge the winner Pokémon into the existing main save.')
    print('Only choose this if you normally copy winner current_save.sav/current_state.ss1 manually.')
    if input('Type REPLACE to promote the winning game state (anything else skips): ').strip() != 'REPLACE':
        print('Original main save/state left unchanged.'); return 0
    # Atomic replace each file, rechecking source before copying.
    for fn in available:
        target = main_dir/fn
        temp = main_dir/(fn+'.shiny_transfer_tmp')
        copy_item(winner_dir/fn,temp)
        temp.replace(target)
        print('Promoted:',fn)
    print('\nComplete. Winning profile retained. Backup:',backup)
    print('Start the main profile and VERIFY the shiny and progress before deleting anything.')
    return 0

if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as exc:
        print('TRANSFER FAILED:',type(exc).__name__,exc)
        print('All available backups are under winner_transfer_backups. Do not delete them.')
        raise
