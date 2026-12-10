"""Explicit native-USB ESP32-S3 receiver setup. Never touch game saves or Wi-Fi drivers."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
import time

VERSION="v0.69.24"
COMMIT="46fb5e4be5f7f925fcbd0448690b23bc1daa627a"
ARCHIVE_SHA="504540f589d7f140ee212882cc1176d9980e674bd8a603ba9611dc9d1b49042d"
TOOL_VERSION="5.1.0"
BACKUP_CHUNK=256*1024
BACKUP_RETRIES=4

def sha(path):
    with Path(path).open("rb") as stream:return hashlib.file_digest(stream,"sha256").hexdigest()

def firmware(root):
    base=Path(root)/"wireless_engine"
    manifest=json.loads((base/"bundle.json").read_text(encoding="utf-8"))
    if (manifest.get("schema"),manifest.get("version"),manifest.get("commit"),manifest.get("upstream_archive_sha256"))!=(1,VERSION,COMMIT,ARCHIVE_SHA):
        raise ValueError("Wrong receiver firmware bundle; re-extract the preview.")
    matches=[(name,digest) for name,digest in manifest["files"].items()
             if PurePosixPath(name).name=="pokeldn-radio-s3.bin"]
    if len(matches)!=1:raise ValueError("Exactly one bundled ESP32-S3 receiver image is required.")
    name,digest=matches[0]
    if not name.startswith("pokeldn/") or any(x in ("","..",".") for x in name.split("/")) or "\\" in name or ":" in name:
        raise ValueError("Invalid bundled firmware path.")
    image=base.joinpath(*PurePosixPath(name).parts)
    if not image.resolve().is_relative_to(base.resolve()) or not image.is_file() or sha(image)!=digest:
        raise ValueError("Receiver image hash mismatch; re-extract the preview.")
    with image.open("rb") as stream:header=stream.read(24)
    if len(header)!=24 or header[0]!=0xe9 or int.from_bytes(header[12:14],"little")!=9:
        raise ValueError("Not an ESP32-S3 merged image at offset zero.")
    return image

def flash_identity(output):
    size=re.search(r"Detected flash size:\s*(4|8|16|32)\s*MB\b",output,re.I)
    mac=re.search(r"(?im)^\s*MAC:\s*([0-9a-f]{2}(?::[0-9a-f]{2}){5})\s*$",output)
    if not size or not mac or not re.search(r"ESP32-S3\b",output,re.I):
        raise ValueError("Could not verify actual ESP32-S3 chip, flash size and device identity.")
    if mac.group(1).lower()=="00:00:00:00:00:00":raise ValueError("Invalid board identity.")
    return int(size.group(1))*1024*1024,mac.group(1).lower()

def command(python,port,*args,after="no-reset",before="default-reset"):
    if not re.fullmatch(r"COM[1-9][0-9]{0,3}",port):raise ValueError("Choose a valid USB COM port.")
    return [str(python),"-m","esptool","--chip","esp32s3","--port",port,"--baud","115200","--before",before,"--after",after,*map(str,args)]

def run(args,log,timeout=600):
    env=os.environ.copy()
    for key in ("PYTHONHOME","PYTHONPATH"):env.pop(key,None)
    env["PYTHONNOUSERSITE"]="1"
    p=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=timeout,env=env,
                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    output=p.stdout.decode("utf-8",errors="replace")
    with log.open("a",encoding="utf-8") as stream:stream.write(output+"\n")
    if p.returncode:raise RuntimeError("Receiver setup command failed; see "+str(log))
    return output

def tool_python(root,log,notify):
    envdir=Path(root)/".receiver-tools"
    python=envdir/"Scripts"/"python.exe"
    if not python.is_file():
        notify("Creating private receiver tools (internet required on first use)…")
        run([sys.executable,"-m","venv",str(envdir)],log)
    if not python.is_file():raise RuntimeError("Private receiver tools environment is incomplete.")
    try:
        run([str(python),"-c","import importlib.metadata as m; assert m.version('esptool')=='5.1.0'; import serial"],log,30)
    except RuntimeError:
        notify("Installing pinned receiver tools…")
        run([str(python),"-m","pip","--disable-pip-version-check","--no-input","install","esptool=="+TOOL_VERSION,"pyserial==3.5"],log)
        run([str(python),"-c","import importlib.metadata as m; assert m.version('esptool')=='5.1.0'; import serial"],log,30)
    return python

def segmented_backup(folder,size,call,check_board,notify=lambda message:None,chunk=BACKUP_CHUNK,retries=BACKUP_RETRIES):
    """Read and verify fixed-size sections, retry only failed sections.
    Never produce a completed backup until all sections have passed.
    """
    if size<=0 or chunk<=0 or retries<1:raise ValueError("Invalid backup parameters.")
    folder=Path(folder)
    parts=folder/"parts";parts.mkdir()
    count=(size+chunk-1)//chunk
    records=[]
    for i,offset in enumerate(range(0,size,chunk)):
        length=min(chunk,size-offset)
        final=parts/f"part-{i:03d}.bin"
        partial=parts/f"part-{i:03d}.bin.partial"
        for attempt in range(1,retries+1):
            partial.unlink(missing_ok=True)
            # Identity checks fail closed; no retry on board changes.
            check_board()
            notify(f"Backing up section {i+1}/{count} (attempt {attempt}/{retries}) — do not unplug.")
            try:
                call("read-flash",hex(offset),hex(length),partial)
                if not partial.is_file() or partial.stat().st_size!=length:
                    raise RuntimeError("Incomplete section read.")
                call("verify-flash",hex(offset),partial)
            except (RuntimeError,OSError,subprocess.TimeoutExpired) as exc:
                partial.unlink(missing_ok=True)
                if attempt==retries:
                    raise RuntimeError(f"Section {i+1}/{count} failed after {retries} attempts. No firmware written. Existing verified sections: {parts}") from exc
                continue
            partial.replace(final)
            records.append({"offset":offset,"size":length,"sha256":sha(final)})
            break
    backup=folder/"original-flash.bin"
    pending=folder/"original-flash.bin.partial"
    with pending.open("xb") as out:
        for i,record in enumerate(records):
            part=parts/f"part-{i:03d}.bin"
            if part.stat().st_size!=record["size"] or sha(part)!=record["sha256"]:
                raise ValueError("Backup section changed during assembly; no firmware written.")
            out.write(part.read_bytes())
        out.flush();os.fsync(out.fileno())
    if pending.stat().st_size!=size:raise ValueError("Assembled backup length incorrect; no firmware written.")
    pending.replace(backup)
    return backup,records

def flash(root,port,notify=lambda message:None):
    if os.name!="nt":raise ValueError("Receiver setup currently supports Windows native USB.")
    root=Path(root).resolve();port=port.strip().upper()
    if not re.fullmatch(r"COM[1-9][0-9]{0,3}",port):raise ValueError("Select a native USB COM port.")
    image=firmware(root)
    # Separate private local directory, outside ROM/profile/cloud folders.
    dest=Path(os.environ.get("LOCALAPPDATA",str(Path.home())))/"PokeBot Turbo"/"receiver-backups"
    dest.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix="esp32s3-",dir=dest))
    log=folder/"flash.log"
    python=tool_python(root,log,notify)
    def check_port():
        from radio_platform import inspect
        info=inspect()
        if info["esp32_ports"]!=[port]:
            raise ValueError("Connect exactly one native USB ESP32 board and select its actual COM port.")
    def call(*args,after="no-reset"):
        return run(command(python,port,*args,after=after),log)
    check_port()
    notify("Identifying ESP32-S3 and flash capacity…")
    size,mac=flash_identity(call("flash-id"))
    if image.stat().st_size>size:raise ValueError("Firmware exceeds detected flash capacity.")
    def check_board():
        check_port()
        if flash_identity(call("flash-id"))!=(size,mac):raise ValueError("Board changed during backup; no firmware written.")
    backup,parts=segmented_backup(folder,size,call,check_board,notify)
    (folder/"backup.json").write_text(json.dumps({"chip":"esp32s3","size":size,"sha256":sha(backup),"firmware_sha256":sha(image),"sections":parts,"baud":115200,"esptool":TOOL_VERSION},indent=2),encoding="utf-8")
    check_board()
    # Keep image header settings. Never force, erase entire flash, or modify eFuses.
    notify("Writing receiver firmware. Keep the board connected and powered.")
    call("write-flash","0x0",image,after="hard-reset")
    notify("Verifying programmed firmware and restarting receiver…")
    if flash_identity(call("flash-id"))!=(size,mac):raise ValueError("Board identity changed after write; review backup.")
    call("verify-flash","0x0",image,after="hard-reset")
    notify("Checking receiver HELLO/INFO response…")
    time.sleep(3)
    try:
        output=run([str(python),str(root/"local_radio.py"),"--port",port,"--health","3"],log,45)
        result=json.loads(output)
        if result.get("protocol")!=1 or result.get("status")!="health_pass":raise ValueError("Receiver health check did not pass.")
    except Exception as exc:
        raise RuntimeError("Firmware write verified, but receiver did not respond. Release BOOT, press RESET, then check the receiver again. Backup: "+str(folder)) from exc
    return {"firmware":result["firmware"],"port":port,"backup":str(folder)}
