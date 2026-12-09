"""Private preview launcher. Reads existing dependencies, never changes the installed app."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parent
INSTALLED=Path(os.environ["LOCALAPPDATA"])/"Programs"/"PokeBotTurbo"

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def prepare_core():
    expected=json.loads((ROOT/"mgba-files.json").read_text(encoding="utf-8"))
    for name,sha in expected.items():
        dest=ROOT/name
        if dest.is_file() and digest(dest)==sha:
            continue
        src=INSTALLED/name
        if not src.is_file() or digest(src)!=sha:
            raise RuntimeError("Existing emulator dependency missing or mismatched: "+name+"; no changes made to installed app.")
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copy2(src,dest)
        if digest(dest)!=sha:
            raise RuntimeError("Private emulator dependency copy failed verification.")

def seed(name):
    if not name or Path(name).name!=name or name.startswith("_") or name in (".",".."):
        raise ValueError("Enter a single local test profile name.")
    src=INSTALLED/"profiles"/name
    if not src.is_dir() or src.is_symlink():
        raise ValueError("Local test profile not found.")
    from cloud_save import load_settings
    if any(load_settings(src).get(k) for k in ("auto_upload","auto_download","restore_once")):
        raise ValueError("Cloud-enabled source profiles are blocked.")
    from ruamel.yaml import YAML
    meta=(src/"metadata.yml").read_bytes()
    rom_name=YAML(typ="safe").load(meta.decode("utf-8-sig"))["rom"]["file_name"]
    if Path(rom_name).name!=rom_name:
        raise ValueError("Invalid ROM name.")
    rom=INSTALLED/"roms"/rom_name
    from intelligent_hunt import check_source,crc32
    candidates=sorted((src/"intelligent_hunts").glob("hunt-*/source.ss0"),key=lambda p:p.stat().st_mtime,reverse=True)
    chosen=None
    for p in candidates:
        try:
            raw=p.read_bytes()
            check_source(rom.read_bytes(),raw,"wild")
            battery=(p.parent/"source.sav").read_bytes()
            if len(battery)!=131072:
                continue
            chosen=(raw,battery,p);break
        except (OSError,ValueError):
            continue
    if chosen is None:
        raise ValueError("No compatible wild hunt source snapshot with a 128 KiB battery backup found. Create a fresh local profile instead.")
    raw,battery,p=chosen
    dest=ROOT/"profiles"/"B79.2 local test"
    if dest.exists():
        raise ValueError("B79.2 local test already exists; no files replaced.")
    local_rom=ROOT/"roms"/rom_name
    if local_rom.exists():
        if digest(local_rom)!=digest(rom):
            raise ValueError("Private ROM filename collision.")
    else:
        shutil.copy2(rom,local_rom)
    dest.mkdir()
    (dest/"metadata.yml").write_bytes(meta)
    (dest/"current_state.ss1").write_bytes(raw)
    (dest/"current_save.sav").write_bytes(battery)
    (dest/".cloud-save-settings.json").write_text(json.dumps({"folder":"","auto_upload":False,"auto_download":False,"restore_once":False,"auto_save":False}))
    print("Local test checkpoint copied; source CRC32:",f"{crc32(raw):08x}",flush=True)

def main():
    if ROOT.resolve()==INSTALLED.resolve() or INSTALLED.resolve() in ROOT.resolve().parents:
        raise RuntimeError("Extract this preview outside the existing installation.")
    os.environ["PUGN_ISOLATED_PREVIEW"]="1"
    os.chdir(ROOT)
    for folder in ("profiles","roms"):
        (ROOT/folder).mkdir(exist_ok=True)
    prepare_core()
    from compatibility_metadata import verify,local_root
    verify(local_root())
    from bootstrap_installed import missing_requirements
    from requirements import required_modules,get_requirements_hash
    missing=missing_requirements(required_modules)
    if missing:
        raise RuntimeError("Existing Python dependencies need repair: "+", ".join(missing)+"; this preview will not install them automatically.")
    import mgba, win32api, PIL.ImageTk, sounddevice
    (ROOT/".last-requirements-check").write_text(get_requirements_hash(),encoding="utf-8")
    if not any((ROOT/"profiles").glob("*/metadata.yml")):
        print("Optional: copy a previous local wild-hunt source checkpoint into this preview.")
        name=input("Existing LOCAL test profile name (Enter to skip): ").strip()
        if name:
            seed(name)
    if not any((ROOT/"roms").glob("*.gba")):
        print("Copy your own GBA ROM into:",ROOT/"roms")
        return 1
    return subprocess.call([sys.executable,"-X","utf8",str(ROOT/"pokebot.py")],cwd=ROOT,env=os.environ.copy())

if __name__=="__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("Preview startup stopped:",e)
        sys.exit(1)
