"""Package a complete isolated Windows development preview, not a release installer."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from build_release import clean_files, metadata_files
from build.generate_brand_assets import png, ico
from bundle_pokeldn import add_bundle, DEST

PREFIX="PugN-RNG-Integration/"
ENGINES=("pugn_frame_bench.exe","pugn_frame_bench_0102.exe")

def build(out, modern, legacy, modern_license, legacy_license, pkhex=None, pkhex_license=None, pokeldn_archive=None, pokeldn_source=None):
    if (pokeldn_archive is None)!=(pokeldn_source is None):raise ValueError('Both upstream binary and source archives are required.')
    expected=metadata_files()
    out=Path(out)
    out.parent.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(out,"x",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p,r in clean_files():
            name=r.as_posix()
            if name in {"release.json","compatibility_requirements.json","turbo_icon.png","turbo_icon.ico"}:
                continue
            if name.startswith("modules/data/") and name[len("modules/data/"):] in expected:
                continue
            z.write(p,PREFIX+name)
        z.writestr(PREFIX+"release.json",json.dumps({"name":"PugN Encounter Tools","version":"3.1.0","github_repository":"","update_public_key":""},indent=2))
        z.writestr(PREFIX+"compatibility_requirements.json",json.dumps({"schema":1,"files":expected},sort_keys=True,indent=2)+"\n")
        z.writestr(PREFIX+"turbo_icon.png",png(512))
        z.writestr(PREFIX+"turbo_icon.ico",ico())
        for src,name in zip((modern,legacy),ENGINES):
            z.write(src,PREFIX+"intelligent_engine/"+name)
        for src,name in ((modern_license,"mGBA-0.10.5-LICENSE.txt"),(legacy_license,"mGBA-0.10.2-LICENSE.txt")):
            z.write(src,PREFIX+"intelligent_engine/"+name)
        if pkhex is not None:
            z.write(pkhex,PREFIX+"intelligent_engine/PugN.PKHeXCheck.exe")
            z.write(pkhex_license,PREFIX+"intelligent_engine/PKHeX-LICENSE.txt")
            z.write(ROOT/"engine3/vendor/pokefinder/LICENSE",PREFIX+"intelligent_engine/PokeFinder-LICENSE.txt")
            z.write(ROOT/"integrations/README.md",PREFIX+"RNG-INTEGRATION.md")
        if pokeldn_archive is not None:
            add_bundle(z,PREFIX,pokeldn_archive,pokeldn_source)
        z.write(ROOT/"engine3"/"preview_start.py",PREFIX+"preview_start.py")
        z.write(ROOT/"engine3"/"Ally-X-Driver-Preflight.ps1",PREFIX+"Ally-X-Driver-Preflight.ps1")
        z.writestr(PREFIX+"Start-RNG-Integration.cmd",'@echo off\r\ncd /d "%~dp0"\r\npy -X utf8 preview_start.py\r\nif errorlevel 1 pause\r\n')
        z.writestr(PREFIX+"README-RNG-Integration.txt","Private development preview. Extract into a NEW folder; do not overlay your installation. Run Start-RNG-Integration.cmd. Requires the existing verified local mGBA Python runtime and compatibility metadata. Missing Python packages are installed automatically on first launch into a private .preview-venv folder (internet required); installed app and global Python packages remain unchanged. Optional local test profile import copies a hunt source snapshot and ROM only. Cloud sync is disabled, no signed update feed. Not for distribution; existing third-party review gate remains.\n")
    verify(out, expected, modern, legacy, pokeldn_archive is not None)
    print("PREVIEW_PACKAGE",out,hashlib.sha256(out.read_bytes()).hexdigest())

def verify(out,expected,modern,legacy,bundled=False):
    with zipfile.ZipFile(out) as z:
        names=z.namelist()
        assert len(names)==len(set(names))
        assert z.testzip() is None
        assert all(n.startswith(PREFIX) for n in names)
        assert not any(n.startswith(PREFIX+part+"/") for n in names for part in ("profiles","roms","mgba","shared_monitor_data"))
        assert all(PREFIX+"modules/data/"+n not in names for n in expected)
        assert not any(n.endswith(("latest.json","latest.unsigned.json",".gba",".sav",".ss0",".ss1")) for n in names)
        assert json.loads(z.read(PREFIX+"release.json"))["update_public_key"]==""
        for src,name in zip((modern,legacy),ENGINES):
            assert z.read(PREFIX+"intelligent_engine/"+name)==Path(src).read_bytes()
        if bundled:
            manifest=json.loads(z.read(PREFIX+DEST+"bundle.json"))
            for name,digest in manifest["files"].items():
                assert hashlib.sha256(z.read(PREFIX+DEST+name)).hexdigest()==digest
            assert PREFIX+DEST+"pokeldn/pokeldn.exe" in names
            assert hashlib.sha256(z.read(PREFIX+DEST+"pokeldn-source-"+manifest["version"]+".zip")).hexdigest()==manifest["source_archive_sha256"]
        for n in ("pokebot.py","handheld_ui.py","modules/gui/emulator_screen.py","modules/gui/intelligent_hunt.py","wireless_trade.py","receiver_flash.py","ally_ldn_preflight.py","Ally-X-Driver-Preflight.ps1","preview_start.py","Start-RNG-Integration.cmd"):
            assert PREFIX+n in names

if __name__=="__main__":
    p=argparse.ArgumentParser()
    for name in ("out","modern","legacy","modern-license","legacy-license"):
        p.add_argument("--"+name,type=Path,required=True)
    p.add_argument("--pkhex",type=Path)
    p.add_argument("--pkhex-license",type=Path)
    p.add_argument("--pokeldn-archive",type=Path)
    p.add_argument("--pokeldn-source",type=Path)
    a=p.parse_args()
    build(a.out,a.modern,a.legacy,a.modern_license,a.legacy_license,a.pkhex,a.pkhex_license,a.pokeldn_archive,a.pokeldn_source)
