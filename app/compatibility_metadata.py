"""Verified compatibility metadata preparation from authorized local or online inputs.

Online retrieval occurs automatically when the verified local cache is missing;
setup discloses the network requirement before installation. No downloaded code is
executed and no ROM or save data is uploaded. Exact installed bytes are verified.
The pinned upstream endpoint is a test candidate, not a rights clearance.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
import zipfile

ROOT=Path(__file__).resolve().parent
MANIFEST=ROOT/"compatibility_requirements.json"
ALLOWED={".json",".sym",".txt",".yml",".yaml"}
MAX_FILE=8*1024*1024
MAX_TOTAL=64*1024*1024
MAX_ARCHIVE=256*1024*1024
REFERENCE_REVISION="d8c6a71378c2592e6e0dbf97790a99f913cc546d"
REFERENCE_URL="https://github.com/40Cakes/pokebot-gen3/tree/"+REFERENCE_REVISION
REFERENCE_ARCHIVE_URL="https://codeload.github.com/40Cakes/pokebot-gen3/zip/"+REFERENCE_REVISION


def required(manifest=MANIFEST):
    raw=Path(manifest).read_bytes()
    if len(raw)>128*1024:
        raise ValueError("Compatibility manifest exceeds size limit.")
    doc=json.loads(raw)
    if doc.get("schema")!=1 or not isinstance(doc.get("files"),dict) or not doc["files"]:
        raise ValueError("Invalid compatibility manifest.")
    paths=doc["files"]
    seen=set()
    total=0
    for name, entry in paths.items():
        p=PurePosixPath(name)
        if (not name or p.is_absolute() or p.as_posix()!=name or len(name)>200
            or any(not x or x in (".","..") or x.startswith(".") or not all(c.isascii() and (c.isalnum() or c in "_.-") for c in x) for x in p.parts)
            or p.suffix.lower() not in ALLOWED or name.casefold() in seen):
            raise ValueError("Invalid compatibility path.")
        seen.add(name.casefold())
        if not isinstance(entry,dict) or set(entry)!={"size","sha256"}:
            raise ValueError("Invalid compatibility file record.")
        size=entry["size"]
        digest=entry["sha256"]
        if type(size) is not int or not 0<=size<=MAX_FILE or not isinstance(digest,str) or len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
            raise ValueError("Invalid compatibility file checksum or size.")
        total+=size
    if total>MAX_TOTAL:
        raise ValueError("Compatibility pack exceeds total size limit.")
    return hashlib.sha256(raw).hexdigest(),paths


def local_root(manifest=MANIFEST):
    digest,_=required(manifest)
    return Path(os.getenv("LOCALAPPDATA",str(Path.home())))/"PokeBotTurbo"/"compatibility-data"/digest


def checked_file(folder, name, entry):
    folder=Path(folder).resolve()
    path=folder.joinpath(*PurePosixPath(name).parts)
    if path.resolve()!=path or not path.is_file():
        raise ValueError("Missing or unsafe metadata path: "+name)
    if path.stat().st_size!=entry["size"]:
        raise ValueError("Incompatible metadata size: "+name)
    with path.open("rb") as f:
        raw=f.read(entry["size"]+1)
    if len(raw)!=entry["size"] or hashlib.sha256(raw).hexdigest()!=entry["sha256"]:
        raise ValueError("Incompatible metadata checksum: "+name)
    return raw


def verify(folder, manifest=MANIFEST):
    _,files=required(manifest)
    for name,entry in files.items():
        checked_file(folder,name,entry)
    return Path(folder)



# Only these tables had localized descriptions removed in the published build.
# Transformations are accepted solely when the final bytes match the publisher's
# exact manifest; the installed cache continues to use strict byte verification.
NORMALIZABLE_TABLES={"abilities.json":78,"items.json":377,"moves.json":355}

def _matches(raw,entry):
    return len(raw)==entry["size"] and hashlib.sha256(raw).hexdigest()==entry["sha256"]

def normalize_import(name,raw,entry):
    if len(raw)>MAX_FILE:
        raise ValueError("Support file exceeds size limit: "+name)
    if _matches(raw,entry):
        return raw
    lf=raw.replace(b"\r\n",b"\n")
    candidates=[lf,lf.replace(b"\n",b"\r\n")]
    if name in NORMALIZABLE_TABLES:
        try:
            rows=json.loads(raw)
            if (not isinstance(rows,list) or len(rows)!=NORMALIZABLE_TABLES[name]
                or any(not isinstance(row,dict) or not isinstance(row.get("localised_descriptions"),dict)
                    or set(row["localised_descriptions"])!=set("DEFIJS")
                    or any(not isinstance(value,str) and value is not None for value in row["localised_descriptions"].values()) for row in rows)):
                raise ValueError("Incompatible table schema: "+name)
            for row in rows:
                row["localised_descriptions"]={k:"" for k in row["localised_descriptions"]}
            clean=(json.dumps(rows,indent=4,ensure_ascii=True,allow_nan=False)+"\n").encode("ascii")
            candidates.extend((clean,clean.replace(b"\n",b"\r\n")))
        except (ValueError,TypeError,UnicodeError,RecursionError) as exc:
            raise ValueError("Incompatible support table: "+name) from exc
    for candidate in candidates:
        if _matches(candidate,entry):
            return candidate
    raise ValueError("Incompatible support file checksum: "+name)

def imported_file(folder,name,entry):
    folder=Path(folder).resolve()
    path=folder.joinpath(*PurePosixPath(name).parts)
    if path.resolve()!=path or not path.is_file() or path.stat().st_size>MAX_FILE:
        raise ValueError("Missing, oversized or unsafe support path: "+name)
    with path.open("rb") as f:
        return normalize_import(name,f.read(MAX_FILE+1),entry)

def verify_import_source(folder,manifest=MANIFEST):
    _,files=required(manifest)
    for name,entry in files.items():
        imported_file(folder,name,entry)
    return Path(folder)

def install_local(source, manifest=MANIFEST):
    destination=local_root(manifest)
    if destination.exists():
        try:
            return verify(destination,manifest)
        except (OSError, ValueError):
            # Never replace or delete an invalid cache until a new source is verified.
            pass
    destination.parent.mkdir(parents=True,exist_ok=True)
    _,files=required(manifest)
    stage=Path(tempfile.mkdtemp(prefix=".compat-",dir=destination.parent))
    try:
        for name,entry in files.items():
            raw=imported_file(source,name,entry)
            out=stage.joinpath(*PurePosixPath(name).parts)
            out.parent.mkdir(parents=True,exist_ok=True)
            with out.open("xb") as f:
                f.write(raw)
        verify(stage,manifest)
        if destination.exists():
            # Preserve the invalid cache locally rather than deleting it. The
            # verified staged files are complete before any rename occurs.
            import uuid
            backup=destination.with_name(destination.name+'.invalid-'+uuid.uuid4().hex)
            destination.rename(backup)
            try:
                stage.rename(destination)
            except OSError:
                backup.rename(destination)
                raise
        else:
            stage.rename(destination)
        return destination
    finally:
        if stage.exists():
            shutil.rmtree(stage)



def install_archive(source, manifest=MANIFEST):
    """Read only the manifest's expected files from an authorized local ZIP.
    No extraction of arbitrary archive paths, executable code or ROMs.
    """
    source=Path(source)
    if source.stat().st_size>MAX_ARCHIVE:
        raise ValueError("Support archive exceeds size limit.")
    _,files=required(manifest)
    with zipfile.ZipFile(source) as z:
        entries=z.infolist()
        if len(entries)>20000:
            raise ValueError("Support archive contains too many entries.")
        index={}
        for info in entries:
            if info.is_dir():
                continue
            name=info.filename
            p=PurePosixPath(name)
            if p.is_absolute() or p.as_posix()!=name or any(x in (".","..") for x in p.parts) or "\\" in name or ":" in name:
                raise ValueError("Unsafe archive path.")
            folded=name.casefold()
            if folded in index:
                raise ValueError("Duplicate archive path.")
            index[folded]=info
        first=next(iter(files))
        candidates=[]
        for info in index.values():
            name=info.filename
            if name==first or name.endswith("/"+first):
                prefix=name[:-len(first)]
                if all((prefix+n).casefold() in index for n in files):
                    candidates.append(prefix)
        if len(candidates)!=1:
            raise ValueError("Archive must contain exactly one complete matching support folder.")
        prefix=candidates[0]
        if sum(index[(prefix+n).casefold()].file_size for n in files)>MAX_TOTAL:
            raise ValueError("Support archive data exceeds total size limit.")
        with tempfile.TemporaryDirectory(prefix="pugn-support-") as stage:
            stage=Path(stage)
            for name,entry in files.items():
                info=index[(prefix+name).casefold()]
                if info.filename!=prefix+name or info.file_size>MAX_FILE or info.flag_bits&1:
                    raise ValueError("Incompatible archive file: "+name)
                if (info.external_attr>>16)&0o170000 == 0o120000:
                    raise ValueError("Archive symlinks are not accepted.")
                with z.open(info) as inp:
                    data=normalize_import(name,inp.read(MAX_FILE+1),entry)
                out=stage.joinpath(*PurePosixPath(name).parts)
                out.parent.mkdir(parents=True,exist_ok=True)
                out.write_bytes(data)
            return install_local(stage,manifest)


def download_reference_archive(manifest=MANIFEST, report=None):
    """Fetch the pinned test reference as part of first-launch preparation.

    Refuse redirects and bound the response size and duration. The existing ZIP
    importer verifies each normalized file before committing anything to cache.
    Temporary downloads are removed even after a failure.
    """
    import time
    import urllib.request
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            raise ValueError("Unexpected redirect from support source.")
    destination=local_root(manifest)
    if destination.exists():
        try:
            return verify(destination,manifest)
        except (OSError,ValueError):
            pass
    opener=urllib.request.build_opener(NoRedirect())
    request=urllib.request.Request(REFERENCE_ARCHIVE_URL,headers={
        "User-Agent":"PugN-Encounter-Tools/2.5.9","Accept":"application/zip",
        "Accept-Encoding":"identity"})
    deadline=time.monotonic()+300
    if report:
        report("Downloading compatible support archive...")
    with tempfile.TemporaryDirectory(prefix="pugn-support-download-") as stage:
        archive=Path(stage)/"reference.zip"
        with opener.open(request,timeout=20) as response:
            if response.geturl()!=REFERENCE_ARCHIVE_URL or response.status!=200:
                raise ValueError("Unexpected response from support source.")
            length=response.headers.get("Content-Length")
            expected=None if length is None else int(length)
            if expected is not None and not 0<expected<=MAX_ARCHIVE:
                raise ValueError("Support archive exceeds size limit or is empty.")
            total=0
            with archive.open("xb") as out:
                while True:
                    if time.monotonic()>deadline:
                        raise TimeoutError("Support download timed out.")
                    chunk=response.read(64*1024)
                    if not chunk:
                        break
                    total+=len(chunk)
                    if total>MAX_ARCHIVE or (expected is not None and total>expected):
                        raise ValueError("Support archive exceeds declared size.")
                    out.write(chunk)
            if not total or (expected is not None and total!=expected):
                raise ValueError("Incomplete support download.")
        if report:
            report("Download complete. Verifying and preparing support files...")
        return install_archive(archive,manifest)


def find_previous_data(root=ROOT, manifest=MANIFEST):
    """Search only this installation and its Setup-created sibling backups."""
    # Windows may provide an 8.3 short name (e.g. RUNNER~1). Canonicalize
    # the installation parent before checking descendants for redirection.
    root=Path(root).resolve()
    candidates=[root/"modules"/"data"]
    candidates.extend(
        p/"modules"/"data" for p in sorted(
            root.parent.glob(root.name+".backup-*"), reverse=True
        ) if p.is_dir() and not p.is_symlink()
        and not (hasattr(p,"is_junction") and p.is_junction())
    )
    for folder in candidates:
        try:
            if folder.is_dir() and folder.resolve()==folder.absolute():
                return verify(folder,manifest)
        except (OSError, ValueError):
            continue
    return None


def selected_data_folder(folder, manifest=MANIFEST):
    """Accept an old installation folder, a modules folder, or data itself."""
    folder=Path(folder).resolve()
    for candidate in (folder,folder/"modules"/"data",folder/"data"):
        try:
            return verify_import_source(candidate,manifest)
        except (OSError, ValueError):
            continue
    raise ValueError("No matching game support files were found in that folder. Choose a compatible authorized data folder or source checkout.")


def require_for_launch(parent):
    if not MANIFEST.is_file():
        return True  # Existing private, bundled-data builds.
    dest=local_root()
    if dest.exists():
        try:
            verify(dest)
            return True
        except (OSError, ValueError):
            pass  # Only replace an invalid cache after a verified repair.

    import queue
    import threading
    import tkinter as tk
    from tkinter import ttk
    from update_ready import signal_ready

    _,required_files=required()
    count=len(required_files)
    window=tk.Toplevel(parent)
    window.title("PugN Encounter Tools - Preparing application")
    window.resizable(True,True)
    frame=ttk.Frame(window,padding=16)
    frame.pack(fill="both",expand=True)
    heading=ttk.Label(frame,text="Preparing your game tools",font=("Segoe UI",16,"bold"))
    heading.pack(anchor="w")
    description=ttk.Label(frame,wraplength=440,justify="left",text=(
        f"Setup is automatically preparing {count} verified support files from the pinned "
        "GitHub compatibility source. No ROM or save files are uploaded. "
        "The application will open automatically when preparation finishes."
    ))
    description.pack(fill="x",pady=(8,12))
    status=tk.StringVar(value="Connecting to the support source...")
    status_label=ttk.Label(frame,textvariable=status,wraplength=440,justify="left")
    status_label.pack(fill="x",pady=(0,4))
    progress=ttk.Progressbar(frame,mode="indeterminate")
    progress.pack(fill="x",pady=(0,8))
    recovery=ttk.Frame(frame)
    error_detail=ttk.Label(frame,wraplength=440,justify="left")
    result=False
    busy=False
    events=queue.Queue()

    def close():
        if not busy:
            window.destroy()

    def poll_import():
        nonlocal result,busy
        try:
            ok,detail=events.get_nowait()
        except queue.Empty:
            window.after(100,poll_import)
            return
        if ok is None:
            status.set(detail)
            window.after(100,poll_import)
            return
        progress.stop()
        progress.configure(mode="determinate",maximum=1,value=1 if ok else 0)
        busy=False
        if ok:
            status.set(f"All {count} support files verified. Opening application...")
            result=True
            window.after(350,window.destroy)
        else:
            heading.configure(text="Could not finish preparation")
            status.set("Check your internet connection, then select Retry. Your saves are unchanged.")
            error_detail.configure(text=detail[:500])
            error_detail.pack(fill="x",pady=(4,8))
            recovery.pack(fill="x",pady=(4,0))
            window.update_idletasks()
            screen_height=max(100,window.winfo_screenheight()-100)
            width=max(window.winfo_width(),min(540,window.winfo_screenwidth()-40))
            height=min(screen_height,max(window.winfo_height(),window.winfo_reqheight()+20))
            window.geometry(f"{width}x{height}")

    def start_preparation():
        nonlocal busy
        if busy or result:
            return
        busy=True
        recovery.pack_forget()
        error_detail.pack_forget()
        heading.configure(text="Preparing your game tools")
        status.set("Connecting to the support source...")
        progress.configure(mode="indeterminate")
        progress.start(12)

        def worker():
            try:
                download_reference_archive(report=lambda detail:events.put((None,detail)))
                events.put((True,""))
            except Exception as exc:
                events.put((False,str(exc)))

        threading.Thread(target=worker,daemon=True).start()
        window.after(100,poll_import)

    ttk.Button(recovery,text="Retry",command=start_preparation).pack(side="left",fill="x",expand=True,padx=(0,4))
    ttk.Button(recovery,text="Close",command=close).pack(side="left",fill="x",expand=True,padx=(4,0))

    def fit_text(event):
        width=max(180,event.width-32)
        for label in (description,status_label,error_detail):
            label.configure(wraplength=width)

    frame.bind("<Configure>",fit_text)
    window.protocol("WM_DELETE_WINDOW",close)
    window.update_idletasks()
    window.minsize(min(440,window.winfo_screenwidth()-40),min(window.winfo_reqheight(),window.winfo_screenheight()-100))
    window.geometry(f"{min(540,window.winfo_screenwidth()-40)}x{min(window.winfo_reqheight()+28,window.winfo_screenheight()-100)}")
    window.deiconify()
    window.lift()
    window.after_idle(signal_ready)
    window.after_idle(start_preparation)
    parent.wait_window(window)
    return result


def data_path():
    if not MANIFEST.is_file():
        return ROOT/"modules"/"data"
    dest=local_root()
    if not dest.is_dir():
        raise RuntimeError("Compatible local metadata is missing. Launch using the installed shortcut to prepare support files.")
    return dest
