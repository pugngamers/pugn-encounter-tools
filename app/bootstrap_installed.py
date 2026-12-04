"""First-launch dependency validation for the native Windows shortcut.

No package install occurs without an explicit GUI confirmation. Normal launches
remain windowless. Existing Python environments are reused, not replaced.
"""
from __future__ import annotations
import importlib.metadata as metadata
import os
from pathlib import Path
import struct
import subprocess
import sys
import traceback

ROOT = Path(__file__).resolve().parent


def missing_requirements(requirements):
    try:
        from packaging.requirements import Requirement
    except ImportError:
        try:
            from pip._vendor.packaging.requirements import Requirement
        except ImportError:
            return ['pip / packaging (repair your Python installation)']
    missing = []
    for spec in requirements:
        req = Requirement(spec)
        try:
            version = metadata.version(req.name)
        except metadata.PackageNotFoundError:
            missing.append(spec)
            continue
        if req.specifier and not req.specifier.contains(version, prereleases=True):
            missing.append(f'{spec} (installed {version})')
    return missing


def main():
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    restart = False
    try:
        if struct.calcsize('P') != 8 or not (sys.version_info.major == 3 and 11 <= sys.version_info.minor <= 15):
            raise RuntimeError('Use a supported 64-bit Python version (3.11–3.15), preferably 3.12 or newer.')
        from compatibility_metadata import require_for_launch
        if not require_for_launch(root):
            return
        from requirements import required_modules, get_requirements_hash
        missing = missing_requirements(required_modules)
        if missing:
            if "--after-repair" in sys.argv:
                raise RuntimeError("Packages still missing after repair: " + ", ".join(missing))
            body = ('Some required Python packages are missing or out of date:\n\n' + '\n'.join(missing) +
                    '\n\nInstall the required packages into your selected Python environment now? '
                    'This needs internet access and may update packages used by other Python applications. '
                    'A temporary terminal will show installation progress. No game saves are changed.')
            if not messagebox.askyesno('Application prerequisites', body, parent=root):
                return
            code = subprocess.call([sys.executable, '-c', 'from requirements import update_requirements; update_requirements(ask_for_confirmation=False)'],
                                   cwd=ROOT, creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))
            if code:
                raise RuntimeError('Dependency installation failed. Run the Setup EXE again to repair the private runtime.')
            # Packages with .pth startup hooks require a fresh interpreter.
            restart = True
        else:
            # Verify critical native imports in addition to distribution versions.
            import mgba
            import win32api
            import psutil
            import PIL.ImageTk
            import sounddevice
            (ROOT / '.last-requirements-check').write_text(get_requirements_hash(), encoding='utf-8')
    except Exception as exc:
        logs = ROOT / 'shared_monitor_data'
        logs.mkdir(exist_ok=True)
        log = logs / 'installed-startup-error.log'
        log.write_text(traceback.format_exc(), encoding='utf-8')
        messagebox.showerror('PugN Encounter Tools startup', f'{exc}\n\nDetails: {log}\n\nRun the Setup EXE again to repair the private runtime.', parent=root)
        return
    finally:
        root.destroy()
    if restart:
        subprocess.check_call([sys.executable, str(Path(__file__).resolve()), "--after-repair"], cwd=ROOT)
        return
    from quiet_start import main as start
    start()


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        try:
            import tkinter as tk
            from tkinter import messagebox
            r = tk.Tk(); r.withdraw()
            messagebox.showerror('PugN Encounter Tools startup', str(exc), parent=r)
            r.destroy()
        except Exception:
            raise
