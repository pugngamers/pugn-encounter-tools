"""PokéBot 20261026.0 optional multi-instance starter launcher.

Called once from modules.modes.starters.choose_starter(), after user chooses
starter. The current game window counts as instance 1. Remaining instances
use isolated profile directories copied from the SOURCE IN-GAME SAVE only.

Never edits save data, ROM or RNG. Does not promise RNG independence.
"""
from __future__ import annotations

import os
from pathlib import Path

from starter_batch_coordinator import BATCH_ENV, read_winner
import shutil
import subprocess
import sys
import time
import uuid

_ROOT = Path(__file__).resolve().parent
_BATCH_CHILD = "POKEBOT_STARTER_BATCH_CHILD"
_AUTO_STARTER = "POKEBOT_STARTER_CHOICE"
_has_launched_batch = False


def preselected_starter(valid_choices: tuple[str, ...]) -> str | None:
    """Return starter for a batch child without displaying the choice dialog."""
    if os.environ.get(_BATCH_CHILD) != "1":
        return None
    chosen = os.environ.get(_AUTO_STARTER, "")
    return chosen if chosen in valid_choices else None


def _show_error(message: str) -> None:
    print("[Starter batch] " + message, file=sys.stderr)
    try:
        from tkinter import messagebox
        from modules.context import context
        if context.gui is not None and not context.gui.is_headless:
            messagebox.showerror("Starter batch launch", message, parent=context.gui.window)
    except Exception:
        pass


def _copy_new_profiles(source_profile: Path, choice: str, extra_count: int) -> list[str]:
    """Create isolated, never-before-used profile folders; no prior state/history."""
    saved = source_profile / "current_save.sav"
    metadata = source_profile / "metadata.yml"
    if not (saved.is_file() and metadata.is_file()):
        raise RuntimeError(
            "Your current profile needs metadata.yml and current_save.sav. "
            "Save normally inside Oak's laboratory BEFORE taking a starter. "
            "The source profile has not been changed."
        )
    if saved.stat().st_size < 1000:
        raise RuntimeError("The source profile's in-game save appears empty or incomplete.")
    profiles_dir = _ROOT / "profiles"
    if not (_ROOT / "pokebot.py").is_file():
        raise RuntimeError("Could not locate pokebot.py beside starter_batch_launcher.py")
    profiles_dir.mkdir(parents=True, exist_ok=True)
    # Unique per invocation to avoid overwriting previous saves, reset history or stats.
    while True:
        tag = uuid.uuid4().hex[:6].upper()
        # PokéBot's interactive profile picker omits names beginning with "_".
        # Such profiles can still be loaded by an explicit CLI profile name.
        # This keeps bot worker profiles out of the initial "choose profile" menu.
        names = [f"_S{tag}{i:02d}" for i in range(2, extra_count + 2)]
        if not any((profiles_dir / name).exists() for name in names):
            break
    made = []
    try:
        for name in names:
            directory = profiles_dir / name
            directory.mkdir(parents=False, exist_ok=False)
            made.append(directory)
            shutil.copy2(metadata, directory / "metadata.yml")
            shutil.copy2(saved, directory / "current_save.sav")
    except Exception:
        for directory in made:
            shutil.rmtree(directory, ignore_errors=True)
        raise
    return names


def _launch_children(names: list[str], starter: str, batch_id: str) -> None:
    logs = _ROOT / "shared_monitor_data" / "bot_logs"
    logs.mkdir(parents=True, exist_ok=True)
    for name in names:
        if read_winner(batch_id) is not None:
            print("[Starter batch] Shiny already found; skipping remaining launches.")
            break
        env = os.environ.copy()
        env[BATCH_ENV] = batch_id
        env[_BATCH_CHILD] = "1"
        env[_AUTO_STARTER] = starter
        # IMPORTANT (Windows): child stdout/stderr are redirected to a log file.
        # Without an explicit encoding Python can select cp1252, which crashes
        # Rich's encounter panel on symbols such as the male/female signs.
        # This affects *only* launched workers; the main main profile bot is unchanged.
        env["PYTHONIOENCODING"] = "utf-8:backslashreplace"
        env["PYTHONUTF8"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        # -u writes error messages immediately, even if the child exits abruptly.
        cmd = [sys.executable, "-u", str(_ROOT / "pokebot.py"), name,
               "-m", "Starters", "-s", "0"]
        log_path = logs / f"{name}.log"
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"\n=== Launch worker {name} at {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
            log.write(f"Python: {sys.executable}\nWorking folder: {_ROOT}\n")
            log.flush()
            process = subprocess.Popen(
                cmd, cwd=str(_ROOT), env=env,
                stdout=log, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        # Stagger launches; this does NOT guarantee independent RNG results.
        time.sleep(1.1)
        status = process.poll()
        if status is not None:
            print(f"[Starter batch] {name} exited early (code {status}). "
                  f"Read {log_path} for the actual error.", file=sys.stderr)


def _start_dashboard(expected_count: int, batch_id: str) -> None:
    dashboard = _ROOT / "shared_dashboard.py"
    if not dashboard.is_file():
        raise RuntimeError("shared_dashboard.py not installed in the PokéBot folder")
    # One visible command prompt is dedicated to monitoring ALL processes.
    # No child receives the auto-launch trigger on its own command line.
    subprocess.Popen(
        [sys.executable, str(dashboard), "--expected", str(expected_count),
         "--since", str(int(time.time()) - 3), "--batch", batch_id],
        cwd=str(_ROOT),
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )


def launch_from_starter_choice(starter: str) -> None:
    """Prompt for total instance count after selecting a starter and auto-start."""
    global _has_launched_batch
    if os.environ.get(_BATCH_CHILD) == "1" or _has_launched_batch:
        return
    from modules.context import context
    if context.gui is None or context.gui.is_headless:
        # Headless mode keeps upstream behavior; no Tk dialogs.
        return
    from tkinter import simpledialog
    count = simpledialog.askinteger(
        "Starter hunt: number of bots",
        f"You selected {starter}.\n\n"
        "How many PokéBot windows should run?\n"
        "Include this window in the total (1–35).",
        initialvalue=6, minvalue=1, maxvalue=35,
        parent=context.gui.window,
    )
    if count is None:
        return  # dialog canceled: continue hunting in the original window only
    _has_launched_batch = True
    context.emulation_speed = 0  # Unthrottled for this already-open parent window
    source = context.profile.path
    try:
        children = _copy_new_profiles(source, starter, count - 1) if count > 1 else []
        # Associate only the windows in THIS launch with this shiny shutdown group.
        # Parent plugin detects this environment flag lazily; it was already loaded.
        batch_id = uuid.uuid4().hex
        os.environ[BATCH_ENV] = batch_id
        # Start monitor before children so batch events are visible as soon as they report.
        _start_dashboard(count, batch_id)
        if children:
            _launch_children(children, starter, batch_id)
        context.message = f"Starter batch: {count} bot(s), {starter}. Dashboard launched."
    except Exception as error:
        _show_error(
            f"Could not start all starter bots: {error}\n\n"
            "The original bot can continue, but check the dashboard/logs. "
            "Already-started processes must be closed separately."
        )
