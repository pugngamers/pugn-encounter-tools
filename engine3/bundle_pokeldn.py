"""Private preview packaging of an unchanged, pinned third-party distribution.

No network at runtime. Distribution review of corresponding dependency sources
and other rights remains mandatory before a public release.
"""
import hashlib
import json
from pathlib import Path, PurePosixPath
import stat
import subprocess
import tempfile
import zipfile

VERSION="v0.69.24"
COMMIT="46fb5e4be5f7f925fcbd0448690b23bc1daa627a"
URL="https://github.com/Decryptu/pokeldn/releases/download/"+VERSION+"/pokeldn-windows-x64.zip"
DIGEST="504540f589d7f140ee212882cc1176d9980e674bd8a603ba9611dc9d1b49042d"
SIZE=71616511
DEST="wireless_engine/"
MAX_UNPACKED=600*1024*1024

def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()

def checked_entries(z):
    seen=set()
    total=0
    for i in z.infolist():
        # ZipInfo normalizes backslashes on Windows and truncates NULs.
        # Validate the original central-directory name before using filename.
        name=i.orig_filename
        if name!=i.filename or "\x00" in name:
            raise ValueError("Noncanonical companion archive path: "+repr(name))
        p=PurePosixPath(name)
        if (not name.startswith("pokeldn/") or "\\" in name or ":" in name
                or any(x in (".","..","") or x.endswith(("."," ")) for x in name.rstrip("/").split("/"))
                or stat.S_ISLNK(i.external_attr>>16)):
            raise ValueError("Unsafe companion archive path: "+name)
        key=name.rstrip("/").casefold()
        if key in seen:raise ValueError("Duplicate companion archive path: "+name)
        seen.add(key)
        if i.is_dir():continue
        if p.name.lower() in ("prod.keys","title.keys","settings.json") or p.suffix.lower() in (".gba",".sav",".keys",".ss0",".ss1"):
            raise ValueError("Unexpected private or game file: "+name)
        total+=i.file_size
        if total>MAX_UNPACKED:raise ValueError("Companion archive exceeds size limit")
        yield i

def check_source(source):
    with zipfile.ZipFile(source) as z:
        prefix="pokeldn-"+COMMIT+"/"
        names=z.namelist()
        if not names or not all(n.startswith(prefix) for n in names):
            raise ValueError("Expected exact pinned source snapshot")
        license=z.read(prefix+"LICENSE")
        if b"GNU AFFERO GENERAL PUBLIC LICENSE" not in license:
            raise ValueError("Upstream AGPL notice missing")
        for n in (prefix+"gui/main.py",prefix+"scripts/pack_app.py",prefix+"bin/frlg_trade_join.py",prefix+"README.md"):
            if n not in names:raise ValueError("Incomplete upstream source: "+n)
        if z.testzip() is not None:raise ValueError("Corrupt upstream source")
        return license

def smoke(exe):
    # This exercises the actual frozen application's headless command dispatch,
    # imports and argument parser, without connecting to hardware or reading keys.
    with tempfile.TemporaryDirectory() as temp:
        import os
        env={k:v for k,v in os.environ.items() if not k.upper().startswith("POKELDN_")}
        env["POKELDN_DATA"]=temp
        run=subprocess.run([str(exe),"--run","bin/frlg_trade_join.py","--help"],
            cwd=str(exe.parent),env=env,stdin=subprocess.DEVNULL,capture_output=True,
            timeout=60,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode or b"--live" not in run.stdout or b"--slot" not in run.stdout:
            raise ValueError("Bundled headless smoke test failed: "+(run.stdout+run.stderr)[-1500:].decode("utf-8",errors="replace"))
        print("POKELDN_HEADLESS_HELP_PASS")

def add_bundle(out,prefix,archive,source,*,run_smoke=True):
    archive,source=Path(archive),Path(source)
    if archive.stat().st_size!=SIZE or sha(archive)!=DIGEST:
        raise ValueError("Unexpected upstream PokeLDN archive hash or size")
    license=check_source(source)
    with tempfile.TemporaryDirectory() as temp,zipfile.ZipFile(archive) as z:
        base=Path(temp)
        files=list(checked_entries(z))
        names={i.filename for i in files}
        if "pokeldn/pokeldn.exe" not in names or not any(n.startswith("pokeldn/_internal/") for n in names):
            raise ValueError("Incomplete PokeLDN onedir package")
        for i in files:
            target=base.joinpath(*PurePosixPath(i.filename).parts)
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(z.read(i))
        exe=base/"pokeldn"/"pokeldn.exe"
        if exe.read_bytes()[:2]!=b"MZ":raise ValueError("Not a Windows executable")
        if run_smoke:smoke(exe)
        hashes={}
        for i in files:
            target=base.joinpath(*PurePosixPath(i.filename).parts)
            hashes[i.filename]=sha(target)
            out.write(target,prefix+DEST+i.filename)
        out.writestr(prefix+DEST+"LICENSE-PokeLDN.txt",license)
        out.write(source,prefix+DEST+"pokeldn-source-"+VERSION+".zip")
        manifest={"schema":1,"version":VERSION,"commit":COMMIT,
            "upstream_archive_url":URL,"upstream_archive_sha256":DIGEST,
            "source_archive_sha256":sha(source),"files":hashes}
        out.writestr(prefix+DEST+"bundle.json",json.dumps(manifest,indent=2,sort_keys=True))
        out.writestr(prefix+DEST+"NOTICE.txt",
            "PokeLDN by Decryptu and contributors. Unmodified Windows release "+VERSION+
            ". AGPLv3; see LICENSE-PokeLDN.txt and pinned upstream source ZIP.\n"
            "Upstream: https://github.com/Decryptu/pokeldn\n"
            "Source: https://github.com/Decryptu/pokeldn/tree/"+COMMIT+"\n"
            "Original notices and component files are preserved. Private validation bundle only; "
            "review full corresponding source for dependencies and all other rights before public distribution.\n"
            "Not affiliated with Nintendo or The Pokemon Company. No Switch keys, ROMs or user saves supplied.\n")
