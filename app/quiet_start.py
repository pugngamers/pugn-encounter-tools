"""Windows GUI-only launcher with a hidden console subprocess and a recovery log."""
from pathlib import Path
import os, subprocess, sys

ROOT=Path(__file__).resolve().parent

def main():
    # pythonw is just the bootstrap; the bot needs real stdio handles.
    executable=Path(sys.executable)
    if executable.name.lower()=='pythonw.exe': executable=executable.with_name('python.exe')
    logdir=ROOT/'shared_monitor_data'; logdir.mkdir(exist_ok=True)
    logfile=logdir/f'startup-{os.getpid()}.log'
    env=os.environ.copy(); env.update(PYTHONFAULTHANDLER='1', PYTHONUTF8='1', PYTHONIOENCODING='utf-8:replace', POKEBOT_QUIET_START='1')
    with logfile.open('wb') as log:
        p=subprocess.Popen([str(executable),str(ROOT/'pokebot.py'),*sys.argv[1:]],cwd=ROOT,env=env,
                           stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        code=p.wait()
    if code == 3221225477 or code == -1073741819:
        raise RuntimeError(f'Native Windows memory access violation (0xC0000005). Send this startup log: {logfile}. Do not overwrite your cloud save while troubleshooting.')
    if code:
        raise RuntimeError(f'The application exited with code {code}. See {logfile}. If dependencies need installation, run Setup again to repair the private runtime.')

if __name__=='__main__':
    try: main()
    except BaseException as exc:
        try:
            from tkinter import Tk,messagebox
            root=Tk();root.withdraw();messagebox.showerror('PugN Encounter Tools startup',str(exc),parent=root);root.destroy()
        except Exception: pass
