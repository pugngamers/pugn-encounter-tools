"""One-shot readiness signal for the installer splash, never part of game saves."""
import os
import tempfile
from pathlib import Path
import json

ROOT=Path(__file__).resolve().parent

def signal_ready():
    try:
        value=os.environ.get('PBTURBO_SPLASH_READY','')
        if not value: return False
        target=Path(value)
        if target.name!='ready.txt' or not target.parent.name.startswith('PBTurbo-SetupEngine-') or target.parent.resolve().parent!=Path(tempfile.gettempdir()).resolve() or not target.parent.is_dir(): return False
        v=json.loads((ROOT/'release.json').read_text(encoding='utf-8'))['version']
        with target.open('x',encoding='utf-8') as f: f.write(v)
        return True
    except (OSError,ValueError,KeyError): return False
