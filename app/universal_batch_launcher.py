"""Single UI entry point for multi-instance shiny hunts (PokéBot 20261026.0).

Compatibility adapter: intentionally delegates to the existing starter, wild,
and static launchers. Their previously tested RNG pacing, shared dashboard,
winner coordination, and cleanup behavior are NOT replaced.

Install beside pokebot.py, with existing starter_batch_launcher.py,
wild_batch_launcher.py, and static_batch_launcher.py also present.
"""
from __future__ import annotations

import os
import sys
import subprocess
from pathlib import Path

STARTER_MODES = frozenset({'Starters'})
WILD_MODES = frozenset({'Spin', 'Sweet Scent', 'Fishing'})
STATIC_MODES = frozenset({'Static Soft Resets', 'Static Run Away', 'Static Gift Resets'})
ALL_MODES = STARTER_MODES | WILD_MODES | STATIC_MODES


def launch_legacy_hunt(mode: str, *, starter: str | None = None) -> None:
    """Invoke one batch-count prompt for the selected hunting mode.

    Underlying launchers own child recursion suppression. Starter selection
    is still performed by PokéBot's existing starter-picker.
    """
    if mode not in ALL_MODES:
        raise ValueError(f'Unsupported multi-instance hunting mode: {mode}')
    # Children should never open a second instance-count dialog, regardless
    # of the selected mode; normal existing launchers also check these.
    if any(os.environ.get(key) == '1' for key in (
        'POKEBOT_STARTER_BATCH_CHILD',
        'POKEBOT_WILD_BATCH_CHILD',
        'POKEBOT_STATIC_BATCH_CHILD',
    )):
        return
    # Parent only: edit live bag BEFORE workers clone the emulator state.
    # Cancel means do not launch a hunt.
    from poke_ball_manager import ask_before_hunt
    if not ask_before_hunt():
        return
    before_batch = os.environ.get('POKEBOT_STARTER_BATCH_ID')
    if mode in STARTER_MODES:
        if not starter:
            raise ValueError('Starter selection is required for the Starters mode')
        from starter_batch_launcher import launch_from_starter_choice
        launch_from_starter_choice(starter)
    elif mode in WILD_MODES:
        from wild_batch_launcher import launch_from_wild_mode
        launch_from_wild_mode(mode)
    else:
        from static_batch_launcher import launch_from_static_mode
        launch_from_static_mode(mode)

    # Each mode's launcher has already opened its dashboard and workers.
    # Tiling operates on Windows GUI windows only, without touching hunt logic.
    if os.name == 'nt':
        _start_batch_grid(before_batch)



# New default is background mode. Hold the legacy toggle file to restore the old GUI launcher.
def launch_hunt(mode: str, *, starter: str | None = None) -> None:
    if os.environ.get('POKEBOT_TURBO_BATCH'):
        from modules.context import context
        if os.environ.get('POKEBOT_TURBO_HANDOFF') == '1':
            context.set_manual_mode()
            context.message = 'Finish catching and save in-game before starting a new hunt.'
        return
    if (Path(__file__).resolve().parent / 'USE_LEGACY_WINDOWS.txt').exists():
        return launch_legacy_hunt(mode, starter=starter)
    from turbo_launch import launch
    launch(mode, starter)


# Compatibility with the original universal launcher UI. Some installed
# modules/gui/emulator_controls.py versions call launch_for_mode(), while
# newer ones call launch_hunt(). Both must route through the same grid helper.
def launch_for_mode(mode: str) -> None:
    launch_hunt(mode)


# Likewise, older modules/modes/starters.py calls these two public functions.
# Preserve the starter choice and avoid any changes to the hunt generator.
def launch_for_starter(starter: str) -> None:
    launch_hunt('Starters', starter=starter)


def preselected_starter(valid_choices: tuple[str, ...]) -> str | None:
    from starter_batch_launcher import preselected_starter as original
    return original(valid_choices)


def _start_batch_grid(previous_batch: str | None) -> None:
    """Start the grid manager only for a freshly created launch batch."""
    batch = os.environ.get('POKEBOT_STARTER_BATCH_ID')
    if not batch or batch == previous_batch:
        return
    try:
        import psutil
        from modules.context import context
        root = Path(__file__).resolve().parent
        parent_proc = psutil.Process(os.getpid())
        workers, dashboard = [], 0
        for proc in parent_proc.children(recursive=False):
            try:
                cmdline = proc.cmdline()
            except (psutil.Error, OSError):
                continue
            names = [Path(arg).name.lower() for arg in cmdline]
            if 'pokebot.py' in names:
                workers.append(proc.pid)
            elif 'shared_dashboard.py' in names:
                # Dashboard started most recently belongs to this batch.
                if '--batch' in cmdline and cmdline[cmdline.index('--batch') + 1] == batch:
                    dashboard = proc.pid
        if not workers:
            return  # One-window hunt: leave GUI at its normal size.
        # Existing EmulatorScreen.scale=1 hides the control pane and shows a
        # compact GBA view; it does not affect emulator execution or RNG.
        os.environ['POKEBOT_GRID_COMPACT'] = '1'
        context.gui._emulator_screen.scale = 1
        helper = root / 'window_grid.py'
        if not helper.is_file():
            return
        subprocess.Popen(
            [sys.executable, str(helper), '--batch', batch,
             '--parent', str(os.getpid()), '--workers', ','.join(map(str, workers)),
             '--dashboard', str(dashboard)],
            cwd=str(root), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
    except Exception as exc:
        print(f'[Window grid] Could not arrange windows: {exc}', file=sys.stderr)
        # No hunting mode, shiny detector, save, or launch is interrupted.
