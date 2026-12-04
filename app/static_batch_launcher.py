"""Optional batch launcher for PokéBot Gen3 static modes (20261026.0).

Uses the existing shared monitor and shiny-stop coordinator. Does not
change ROM, encounters, save data, or RNG. Workers use fresh independent
profile directories copied from the source profile's *last in-game save*.
"""
from __future__ import annotations
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid
import io
import json
import zlib
from PIL import PngImagePlugin
from starter_batch_coordinator import BATCH_ENV, read_winner

ROOT = Path(__file__).resolve().parent
CHILD_ENV = 'POKEBOT_STATIC_BATCH_CHILD'
STATIC_MODES = ('Static Soft Resets', 'Static Run Away', 'Static Gift Resets')
_launched = False


def snapshot_live_emulator(emulator) -> tuple[bytes, bytes]:
    """Make a real mGBA .ss1 PNG and corresponding live Flash save, in memory.

    Must be called from the main GUI callback (not from another thread).
    """
    screenshot = emulator.get_screenshot()
    extras = PngImagePlugin.PngInfo()
    extras.add(b"gbAs", zlib.compress(emulator.get_save_state()))
    output = io.BytesIO()
    screenshot.save(output, format="PNG", pnginfo=extras)
    save = emulator.read_save_data()
    if not save or len(save) < 1000:
        raise RuntimeError("The live emulator save data is empty; workers were not launched.")
    return output.getvalue(), save


def launch_from_static_mode(mode: str) -> None:
    global _launched
    if mode not in STATIC_MODES or _launched or os.environ.get(CHILD_ENV) == '1':
        return
    from modules.context import context
    if context.gui is None or context.gui.is_headless:
        return
    from tkinter import simpledialog, messagebox
    count = simpledialog.askinteger(
        'Static shiny hunt: bot count',
        f'Mode: {mode}\n\nHow many instances? (including this one; 1–35)\n'
        'Workers clone your save and current emulator state.\nSoft reset modes reload the IN-GAME saved position.\n'
        'All copies hunt separately after launching.',
        initialvalue=6, minvalue=1, maxvalue=35,
        parent=context.gui.window,
    )
    if count is None:
        return
    source = context.profile.path
    metadata = source / 'metadata.yml'
    if count > 1 and not metadata.is_file():
        messagebox.showerror('Static batch', 'Profile metadata not found.', parent=context.gui.window)
        return
    if count > 1 and not messagebox.askyesno(
        'Confirm live hunting position',
        'Clone your CURRENT emulator position and in-game save into workers?\n\n'
        'For soft resets, workers restart from your IN-GAME save. Save facing the encounter first. '
        'Make sure you have sufficient Poké Balls and storage.\n\n'
        'Your original profile is not modified.',
        parent=context.gui.window,
    ):
        return
    names = []
    batch = uuid.uuid4().hex
    try:
        if not (ROOT / 'pokebot.py').is_file() or not (ROOT / 'shared_dashboard.py').is_file():
            raise RuntimeError('Required pokebot.py or shared_dashboard.py is missing.')
        if count > 1:
            snapshot_state, snapshot_save = snapshot_live_emulator(context.emulator)
            profiles = ROOT / 'profiles'
            profiles.mkdir(parents=True, exist_ok=True)
            tag = uuid.uuid4().hex[:6].upper()
            for i in range(2, count + 1):
                name = f'_T{tag}{i:02d}'
                folder = profiles / name
                folder.mkdir(exist_ok=False)
                try:
                    shutil.copy2(metadata, folder / 'metadata.yml')
                    (folder / 'current_save.sav').write_bytes(snapshot_save)
                    (folder / 'current_state.ss1').write_bytes(snapshot_state)
                except Exception:
                    shutil.rmtree(folder, ignore_errors=True)
                    raise
                names.append(name)
        # The cleanup process sees ONLY these newly created folders. It cannot
        # delete main profile or any profile outside the exact manifest.
        batch_folder = ROOT / 'shared_monitor_data' / 'batches' / batch
        batch_folder.mkdir(parents=True, exist_ok=False)
        manifest = batch_folder / 'static_workers.json'
        manifest.write_text(json.dumps({'source': source.name, 'workers': names,
                                        'pids': {}, 'batch': batch}), encoding='utf-8')
        _launched = True
        os.environ[BATCH_ENV] = batch
        context.emulation_speed = 0
        subprocess.Popen(
            [sys.executable, str(ROOT / 'shared_dashboard.py'), '--expected', str(count),
             '--since', str(int(time.time()) - 3), '--batch', batch],
            cwd=str(ROOT), creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0),
        )
        logs = ROOT / 'shared_monitor_data' / 'bot_logs'
        logs.mkdir(parents=True, exist_ok=True)
        for name in names:
            if read_winner(batch) is not None:
                break
            env = os.environ.copy()
            env[CHILD_ENV] = '1'
            env[BATCH_ENV] = batch
            env['PYTHONIOENCODING'] = 'utf-8:replace'
            env['PYTHONUTF8'] = '1'
            with (logs / f'{name}.log').open('a', encoding='utf-8') as logfile:
                proc = subprocess.Popen(
                    [sys.executable, str(ROOT / 'pokebot.py'), name, '-m', mode, '-s', '0'],
                    cwd=str(ROOT), env=env, stdout=logfile,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
            # Save child PID in the batch manifest for safe, targeted cleanup.
            data = json.loads(manifest.read_text(encoding='utf-8'))
            data['pids'][name] = proc.pid
            manifest.write_text(json.dumps(data), encoding='utf-8')
            time.sleep(0.8)
        # Cleaner remains isolated from all unrelated batches and profiles.
        subprocess.Popen(
            [sys.executable, str(ROOT / 'static_batch_cleanup.py'), batch],
            cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        context.message = f'Static hunt batch: {count} instance(s), {mode}'
    except Exception as err:
        try:
            messagebox.showerror('Static batch launch failed', f'{err}\n\nExisting workers may need to be closed manually.', parent=context.gui.window)
        except Exception:
            print('[Static batch launch failed]', err, file=sys.stderr)
