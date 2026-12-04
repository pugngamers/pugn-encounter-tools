"""Delete only non-winning temporary static workers after all their bot processes exit.

Runs as an independent process. Intentionally never removes the main source profile,
winner, or dashboard encounter history. Deletes only batch-specific worker logs.
"""
import json
import sys
import time
import shutil
from pathlib import Path
import psutil
from starter_batch_coordinator import read_winner, batch_folder

ROOT = Path(__file__).resolve().parent

def main(batch: str) -> None:
    folder = batch_folder(batch)
    manifest = folder / 'static_workers.json'
    # Wait for actual shiny. No winner means NEVER clean up user data.
    while True:
        winner = read_winner(batch)
        if winner is not None:
            break
        time.sleep(2)
    # Allow other simultaneous shiny detections to finish being recorded.
    time.sleep(8)
    data = json.loads(manifest.read_text(encoding='utf-8'))
    source = data['source']
    names = data['workers']
    pids = data['pids']
    if not isinstance(names, list) or not isinstance(pids, dict):
        return
    protected = {source, winner['profile']}
    # Read extra shiny events; preserves all additional shinies in a race.
    events = ROOT / 'shared_monitor_data' / 'events'
    if events.exists():
        for file in events.glob('*.jsonl'):
            try:
                for line in file.read_text(encoding='utf-8').splitlines():
                    record = json.loads(line)
                    if record.get('batch') == batch and record.get('event') in ('additional_shiny', 'batch_winner'):
                        protected.add(record.get('profile'))
            except (OSError, ValueError):
                pass
    for name in names:
        if name in protected or not isinstance(name, str) or not name.startswith('_T'):
            continue
        profile = ROOT / 'profiles' / name
        if profile.parent != ROOT / 'profiles' or not profile.is_dir():
            continue
        pid = pids.get(name)
        if not isinstance(pid, int):
            continue  # no PID means we cannot safely prove the worker exited
        # Wait until it exits normally. NEVER terminate a process or delete
        # its profile while the emulator could still be saving state.
        while psutil.pid_exists(pid):
            try:
                proc = psutil.Process(pid)
                if 'python' not in proc.name().lower() and 'pokebot' not in proc.name().lower():
                    break  # pid reuse, original worker is gone
                cmd = ' '.join(proc.cmdline()).lower()
                if name.lower() not in cmd:
                    break  # pid reused by unrelated process
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                break
            time.sleep(2)
        shutil.rmtree(profile)
        log = ROOT / 'shared_monitor_data' / 'bot_logs' / (name + '.log')
        log.unlink(missing_ok=True)
    # Keep winner's log for diagnosis and all event data for dashboard history.
    (folder / 'cleanup_complete.txt').write_text('Finished. Source and shiny profiles preserved.\n', encoding='utf-8')

if __name__ == '__main__':
    main(sys.argv[1])
