"""Test a locally available public reference checkout; do not copy it to release artifacts."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"app"))
import compatibility_metadata as c

def main(source):
    source=Path(source).resolve()
    _,files=c.required()
    failures=[]
    for name,entry in files.items():
        try:
            c.imported_file(source,name,entry)
        except (OSError,ValueError) as exc:
            failures.append(f"{name}: {exc}")
    if failures:
        raise RuntimeError("Reference import differs from expected manifest:\n"+"\n".join(failures))
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        with patch.dict(os.environ,LOCALAPPDATA=str(root/"fresh-folder-user")):
            assert not c.local_root().exists()
            dest=c.install_local(source)
            c.verify(dest)
        archive=root/"test-only.zip"
        with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED) as z:
            for name in files:
                z.write(source/name,"reference/modules/data/"+name)
        with patch.dict(os.environ,LOCALAPPDATA=str(root/"fresh-archive-user")):
            assert not c.local_root().exists()
            dest=c.install_archive(archive)
            c.verify(dest)
    print(f"Verified all {len(files)} support files from fresh folder and ZIP inputs; temporary reference copies removed.")

if __name__=="__main__":
    main(sys.argv[1])
