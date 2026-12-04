"""Installer-only provisioning in a dedicated virtual environment. No game data."""
import hashlib,json,os,subprocess,sys,tempfile,urllib.request,zipfile
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parent
URL='https://github.com/hanzi/libmgba-py/releases/download/0.2.0-2/libmgba-py_0.2.0_win64.zip'

def ensure_core():
    expected=json.loads((ROOT/'mgba-files.json').read_text())
    if all((ROOT/n).is_file() and hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in expected.items()): return
    with tempfile.TemporaryDirectory() as tmp:
        p=Path(tmp)/'core.zip'
        with urllib.request.urlopen(URL,timeout=60) as r,p.open('wb') as f:
            if not r.geturl().startswith('https://'):raise RuntimeError('Insecure core download')
            count=0
            while chunk:=r.read(1024*1024):
                count+=len(chunk)
                if count>100*1024*1024:raise RuntimeError('Core download too large')
                f.write(chunk)
        with zipfile.ZipFile(p) as z:
            files={i.filename:i for i in z.infolist() if not i.is_dir()}
            # The known working 2.4.9 core is the exact file allowlist and digest baseline.
            for name,digest in expected.items():
                if name not in files or files[name].file_size>64*1024*1024:raise RuntimeError('Core asset differs from approved version: '+name)
                b=z.read(files[name])
                if hashlib.sha256(b).hexdigest()!=digest:raise RuntimeError('Core checksum differs: '+name)
                out=ROOT/name;out.parent.mkdir(parents=True,exist_ok=True);out.write_bytes(b)

def verify_runtime():
    # Run only in a freshly started interpreter, after site has processed
    # pywin32.pth and registered the package's native DLL directories.
    import tkinter, mgba, win32api, pythoncom, win32com.client, psutil, PIL.ImageTk, sounddevice
    from release_signatures import runtime_self_test
    runtime_self_test()
    from requirements import get_requirements_hash
    (ROOT/'.last-requirements-check').write_text(get_requirements_hash(),encoding='utf-8')
    print('Runtime verification passed.', flush=True)


def main():
    from requirements import required_modules
    marker = ROOT/'.last-requirements-check'
    marker.unlink(missing_ok=True)
    print('Installing Python dependencies...', flush=True)
    subprocess.check_call([sys.executable,'-m','pip','--isolated','install','--disable-pip-version-check','--no-input','--index-url','https://pypi.org/simple',*required_modules])
    print('Preparing verified emulator core...', flush=True)
    ensure_core()
    print('Verifying dependencies in a fresh Python process...', flush=True)
    subprocess.check_call([sys.executable, str(Path(__file__).resolve()), '--verify-only'], cwd=ROOT)

if __name__=='__main__':
    if sys.argv[1:] == ['--verify-only']:
        verify_runtime()
    elif not sys.argv[1:]:
        main()
    else:
        raise SystemExit('Unknown provisioning argument')
